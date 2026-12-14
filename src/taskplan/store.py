"""The `.plan/` store on disk: finding it, locking it, reading and atomically rewriting it.

Flow of a mutation: a command opens `Store.at(root)`, enters `store.transaction(actor)` — which
takes the file lock and loads `tasks.jsonl` into a `Transaction` — changes tasks through the
transaction (each change records an `Event`), and on a clean exit the transaction rewrites
`tasks.jsonl` atomically (`atomic_write_text`) and appends its events to `events.jsonl`. An
exception inside the block writes nothing.

New ids come from the store's `IdSource` (`Transaction.allocate_ids`): in a git repository they
are numbered per clone, past a mark every worktree and branch shares (`repo_ids.py`), and the mark
moves when the id is handed out, so an id a failed transaction took is skipped, never reused.

Reads that change nothing use `store.load_tasks()` under the same lock, so they never see a
half-written file.

A store a newer `tp` wrote may refuse this one (`compat.py`): `Runtime.store` passes the refusal
in, and `transaction` raises it before taking the lock, so reads work and writes do not. On every
write `_commit` keeps the `features` line of `config.toml` in step with the data
(`feature_line.planned_config_text`), writing it before the tasks, and fills in the
`status_since` an older store's tasks lack (`status_dates.filled_status_since`), reading the event
log only while one does.
"""

import contextlib
import dataclasses
import json
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout
from loguru import logger
from pydantic import ValidationError

from .atomic import atomic_write_text
from .errors import ErrorCode, TpError, task_not_found
from .feature_line import planned_config_text
from .features import data_features_used
from .models import Event, Run, Task, format_id, id_number, id_sort_key, utc_now
from .repo_ids import CloneIds, IdSource, LocalIds
from .status_dates import filled_status_since

PLAN_DIR_NAME = ".plan"
DEFAULT_LOCK_TIMEOUT = 10.0
# Called with every task, under the lock, after a transaction that changed any has been written.
type OnCommit = Callable[[Mapping[str, Task]], None]


@dataclasses.dataclass(frozen=True)
class ForeignWrite:
    """What a store reached from another project does on a write (`foreign.py`).

    `guard` runs before every write and may refuse it; `origin` is stamped on every event.
    """

    guard: Callable[[], None]
    origin: str


# Applied to an event's before and after, to keep a value out of the append-only log.
type Redact = Callable[[dict[str, Any]], dict[str, Any]]


@dataclasses.dataclass(frozen=True)
class StorePaths:
    """Every path inside one `.plan/` directory."""

    root: Path
    plan_dir: Path
    config: Path
    tasks: Path
    events: Path
    docs: Path
    lock: Path
    hookstate: Path
    gitignore: Path
    verify_dir: Path
    runs: Path

    @classmethod
    def for_root(cls, root: Path) -> StorePaths:
        """Return the paths of the store under the repo root `root`.

        Args:
            root: The repo root holding `.plan/`.

        Returns:
            The store's paths, all inside `<root>/.plan/`.
        """
        plan_dir = root / PLAN_DIR_NAME
        return cls(
            root=root,
            plan_dir=plan_dir,
            config=plan_dir / "config.toml",
            tasks=plan_dir / "tasks.jsonl",
            events=plan_dir / "events.jsonl",
            docs=plan_dir / "docs",
            lock=plan_dir / ".lock",
            hookstate=plan_dir / ".hookstate",
            gitignore=plan_dir / ".gitignore",
            verify_dir=plan_dir / ".verify",
            runs=plan_dir / "runs.jsonl",
        )


def find_root(start: Path) -> Path | None:
    """Return the nearest directory at or above `start` that holds a `.plan/` directory.

    Args:
        start: The directory to search upward from.

    Returns:
        The repo root, or None when no `.plan/` is found.
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / PLAN_DIR_NAME).is_dir():
            return candidate
    return None


def resolve_root(given: Path | None, cwd: Path) -> Path:
    """Return the store's repo root: `given` (from --root / TP_ROOT) or the nearest found.

    Raises `E_NO_STORE` when neither leads to a `.plan/` directory.

    Args:
        given: The root passed with `--root` or `TP_ROOT`, if any.
        cwd: The directory to search upward from when `given` is None.

    Returns:
        The repo root holding `.plan/`.

    Raises:
        TpError: `E_NO_STORE` when `given`, or `cwd` and its parents, hold no `.plan/`.
    """
    if given is not None:
        root = given.resolve()
        if (root / PLAN_DIR_NAME).is_dir():
            return root
        raise TpError(
            ErrorCode.E_NO_STORE,
            f"no {PLAN_DIR_NAME}/ directory in {root}",
            details={"root": str(root)},
            hint=f"run `tp init --root {root}` or fix --root / TP_ROOT",
        )
    found = find_root(cwd)
    if found is not None:
        return found
    raise TpError(
        ErrorCode.E_NO_STORE,
        f"no {PLAN_DIR_NAME}/ directory in {cwd} or any parent",
        details={"cwd": str(cwd)},
        hint="run `tp init` at the repo root, or pass --root",
    )


def dump_line(data: dict[str, Any]) -> str:
    """Return one compact JSON line, keys in the given order, non-ASCII kept readable.

    Args:
        data: The JSON-ready mapping to write.

    Returns:
        The JSON text, without a trailing newline.
    """
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def serialize_tasks(tasks: Iterable[Task]) -> str:
    """Return the full text of `tasks.jsonl`: one task per line, sorted by id.

    Args:
        tasks: The tasks to write.

    Returns:
        The file text, each line ending in a newline.
    """
    ordered = sorted(tasks, key=_task_sort_key)
    lines = [dump_line(task.model_dump(mode="json")) for task in ordered]
    return "".join(f"{line}\n" for line in lines)


def _task_sort_key(task: Task) -> tuple[str, int]:
    """Return the sort key for a task: its id, numerically within a prefix."""
    return id_sort_key(task.id)


def parse_tasks(text: str, source: Path) -> list[Task]:
    """Parse the text of `tasks.jsonl`, raising `E_CORRUPT` with the bad line's number.

    Args:
        text: The file's text.
        source: The file's path, named in the error.

    Returns:
        The tasks, in file order; blank lines are skipped.

    Raises:
        TpError: `E_CORRUPT` when a line is not a valid task.
    """
    tasks: list[Task] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            tasks.append(Task.model_validate_json(line))
        except ValidationError as exc:
            raise TpError(
                ErrorCode.E_CORRUPT,
                f"{source}:{number} is not a valid task: {exc}",
                details={"path": str(source), "line": number},
                hint="restore the file from git; never edit .plan/*.jsonl by hand",
            ) from exc
    return tasks


def parse_events(text: str, source: Path) -> list[Event]:
    """Parse the text of `events.jsonl`, raising `E_CORRUPT` with the bad line's number.

    Args:
        text: The file's text.
        source: The file's path, named in the error.

    Returns:
        The events, in file order; blank lines are skipped.

    Raises:
        TpError: `E_CORRUPT` when a line is not a valid event.
    """
    events: list[Event] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            events.append(Event.model_validate_json(line))
        except ValidationError as exc:
            raise TpError(
                ErrorCode.E_CORRUPT,
                f"{source}:{number} is not a valid event: {exc}",
                details={"path": str(source), "line": number},
                hint="restore the file from git; never edit .plan/*.jsonl by hand",
            ) from exc
    return events


def parse_runs(text: str, source: Path) -> list[Run]:
    """Parse the text of `runs.jsonl`, raising `E_CORRUPT` with the bad line's number.

    Args:
        text: The file's text.
        source: The file's path, named in the error.

    Returns:
        The runs, in file order; blank lines are skipped.

    Raises:
        TpError: `E_CORRUPT` when a line is not a valid run.
    """
    runs: list[Run] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            runs.append(Run.model_validate_json(line))
        except ValidationError as exc:
            raise TpError(
                ErrorCode.E_CORRUPT,
                f"{source}:{number} is not a valid run: {exc}",
                details={"path": str(source), "line": number},
                hint="restore the file from git; never edit .plan/*.jsonl by hand",
            ) from exc
    return runs


def open_run_id(runs: Iterable[Run]) -> str | None:
    """Return the id of the run that has not ended, or None.

    Args:
        runs: The runs to look through.

    Returns:
        The first run's id with no `ended_at`, or None.
    """
    for run in runs:
        if run.ended_at is None:
            return run.id
    return None


def next_id(existing: Iterable[str], prefix: str) -> str:
    """Return the id after the highest one carrying `prefix`; ids are never reused.

    Args:
        existing: The ids already in use.
        prefix: The id prefix, e.g. `T`.

    Returns:
        The next id, e.g. `T-0022`.
    """
    highest = 0
    for item_id in existing:
        number = id_number(item_id, prefix)
        if number is not None and number > highest:
            highest = number
    return format_id(prefix, highest + 1)


def changed_fields(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the before and after values of only the keys that differ.

    Args:
        before: The mapping before the change.
        after: The mapping after the change.

    Returns:
        The old values and the new values, keyed by the fields that changed.
    """
    old: dict[str, Any] = {}
    new: dict[str, Any] = {}
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            old[key] = before.get(key)
            new[key] = after.get(key)
    return old, new


class Transaction:
    """The tasks of a locked store, plus the events recording every change made to them."""

    def __init__(
        self,
        tasks: list[Task],
        actor: str,
        now: Callable[[], datetime],
        redact: Redact | None = None,
    ) -> None:
        """Index `tasks` by id; `actor` and `now` stamp every event.

        `redact`, when given, rewrites the before and after of every change `replace` records.
        """
        self.tasks: dict[str, Task] = {task.id: task for task in tasks}
        self.events: list[Event] = []
        self.actor = actor
        self.now = now
        self.redact = redact
        # The run open when the transaction began; every event it records carries it.
        self.run: str | None = None
        # Hands out new ids; `Store.transaction` gives the store's, numbered per clone.
        self.ids: IdSource = LocalIds()

    def get(self, task_id: str) -> Task:
        """Return the task with `task_id`, or raise `E_NOT_FOUND`.

        Args:
            task_id: The task's id.

        Returns:
            The task as it stands in this transaction.

        Raises:
            TpError: `E_NOT_FOUND` when no task has the id.
        """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it's TpError
        task = self.tasks.get(task_id)
        if task is None:
            raise task_not_found(task_id)
        return task

    def allocate_id(self, prefix: str) -> str:
        """Return the next unused id for `prefix`.

        Args:
            prefix: The id prefix, e.g. `T`.

        Returns:
            The next id after the highest one in this transaction and, in a git repository, the
            highest any checkout of the clone has handed out.
        """
        return self.allocate_ids([prefix])[0]

    def allocate_ids(self, prefixes: Sequence[str]) -> list[str]:
        """Return a new id for each of `prefixes`, reserved together: a bulk add's whole block.

        Args:
            prefixes: The prefix of each id wanted, in order; a prefix named twice gets two ids.

        Returns:
            The new ids, in order, past this transaction's tasks and the clone's mark.
        """
        return self.ids.reserve(prefixes, self.tasks)

    def add(self, task: Task, action: str = "add") -> None:
        """Insert a new task and record it in full.

        Args:
            task: The task to insert.
            action: The action name recorded on the event.

        Raises:
            TpError: `E_CONFLICT` when a task with the same id exists.
        """
        if task.id in self.tasks:
            msg = f"task {task.id} already exists"
            raise TpError(ErrorCode.E_CONFLICT, msg)
        if task.status_since is None:
            task = task.model_copy(update={"status_since": task.created_at})
        self.tasks[task.id] = task
        self.record(action, task.id, None, task.model_dump(mode="json"))

    def replace(self, task: Task, action: str) -> None:
        """Store an updated copy of an existing task and record the fields that changed.

        Args:
            task: The updated task; its id must already exist.
            action: The action name recorded on the event.
        """
        old = self.get(task.id)
        before, after = changed_fields(old.model_dump(mode="json"), task.model_dump(mode="json"))
        if self.redact is not None:
            before, after = self.redact(before), self.redact(after)
        self.tasks[task.id] = task
        self.record(action, task.id, before, after)

    def record(
        self,
        action: str,
        target: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
    ) -> None:
        """Append an event to be written when the transaction commits.

        Args:
            action: The action name, e.g. `add` or `edit`.
            target: The id of the task or object changed.
            before: The changed fields' old values; None for an addition.
            after: The changed fields' new values.
        """
        event = Event(
            ts=self.now(),
            actor=self.actor,
            action=action,
            target=target,
            before=before,
            after=after,
            run=self.run,
        )
        self.events.append(event)


class Store:
    """One `.plan/` directory: its paths and its lock."""

    def __init__(
        self,
        paths: StorePaths,
        *,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
        on_commit: OnCommit | None = None,
        refusal: TpError | None = None,
        foreign: ForeignWrite | None = None,
    ) -> None:
        """Wrap the store at `paths`.

        `lock_timeout` is how long to wait for another writer; `on_commit` runs after each write.
        `refusal`, when given, is raised by every write: the store needs a newer `tp`. `foreign`,
        when given, guards every write and stamps every event with its origin. New ids are
        numbered per clone (`repo_ids.CloneIds`); a test may replace `ids` with another source.
        """
        self.paths = paths
        self.lock_timeout = lock_timeout
        self.on_commit = on_commit
        self.refusal = refusal
        self.foreign = foreign
        self.ids: IdSource = CloneIds(paths.root, timeout=lock_timeout)
        self._lock = FileLock(paths.lock, timeout=lock_timeout)

    @classmethod
    def at(
        cls,
        root: Path,
        *,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
        on_commit: OnCommit | None = None,
        refusal: TpError | None = None,
        foreign: ForeignWrite | None = None,
    ) -> Store:
        """Return the store under the repo root `root`.

        Args:
            root: The repo root holding `.plan/`.
            lock_timeout: How long to wait for another writer, in seconds.
            on_commit: Runs after each write with the committed tasks.
            refusal: An error every write raises, when this `tp` must not write.
            foreign: A guard for writes from another project's store.

        Returns:
            The store.
        """
        paths = StorePaths.for_root(root)
        return cls(
            paths, lock_timeout=lock_timeout, on_commit=on_commit, refusal=refusal, foreign=foreign
        )

    def ensure_writable(self) -> None:
        """Raise the store's refusal, when this `tp` must not write to it; run a foreign guard."""
        if self.refusal is not None:
            raise self.refusal
        if self.foreign is not None:
            self.foreign.guard()

    @contextlib.contextmanager
    def locked(self) -> Generator[None]:
        """Hold the store's file lock, raising `E_LOCKED` if another process keeps it too long.

        Raises:
            TpError: `E_LOCKED` when the lock is not free within `lock_timeout`.
        """
        try:
            self._lock.acquire()
        except Timeout as exc:
            raise TpError(
                ErrorCode.E_LOCKED,
                f"{self.paths.lock} is held by another process ({exc})",
                details={"lock": str(self.paths.lock), "timeout_s": self.lock_timeout},
                hint="wait for the other tp command to finish; delete the lock file only if none runs",
            ) from exc
        try:
            yield
        finally:
            self._lock.release()

    def load_tasks(self) -> list[Task]:
        """Return every task, sorted by id. Takes the lock.

        Returns:
            The tasks; empty when `tasks.jsonl` does not exist.
        """
        with self.locked():
            return self._read_tasks()

    def load_events(self) -> list[Event]:
        """Return every event in the order it was written. Takes the lock.

        Returns:
            The events; empty when `events.jsonl` does not exist.
        """
        with self.locked():
            if not self.paths.events.is_file():
                return []
            text = self.paths.events.read_text(encoding="utf-8")
        return parse_events(text, self.paths.events)

    def load_runs(self) -> list[Run]:
        """Return every run in `runs.jsonl`, oldest first; none when the file does not exist.

        Returns:
            The runs.
        """
        with self.locked():
            if not self.paths.runs.is_file():
                return []
            text = self.paths.runs.read_text(encoding="utf-8")
        return parse_runs(text, self.paths.runs)

    def _read_tasks(self) -> list[Task]:
        """Return the tasks read from `tasks.jsonl`; the caller holds the lock."""
        if not self.paths.tasks.is_file():
            return []
        tasks = parse_tasks(self.paths.tasks.read_text(encoding="utf-8"), self.paths.tasks)
        return sorted(tasks, key=_task_sort_key)

    def save_tasks(self, tasks: Iterable[Task]) -> None:
        """Rewrite `tasks.jsonl` atomically. Takes the lock.

        Args:
            tasks: Every task the file should hold.
        """
        with self.locked():
            atomic_write_text(self.paths.tasks, serialize_tasks(tasks))

    def append_events(self, events: Iterable[Event]) -> None:
        """Append events to `events.jsonl`, stamped with a foreign write's origin. Takes the lock.

        Args:
            events: The events to append.
        """
        stamped = list(events)
        if self.foreign is not None:
            origin = {"origin": self.foreign.origin}
            stamped = [event.model_copy(update=origin) for event in stamped]
        lines = [dump_line(event.model_dump(mode="json")) for event in stamped]
        if not lines:
            return
        with self.locked(), self.paths.events.open("a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{line}\n" for line in lines)

    @contextlib.contextmanager
    def transaction(
        self,
        actor: str,
        now: Callable[[], datetime] = utc_now,
        redact: Redact | None = None,
        *,
        write: bool = True,
    ) -> Generator[Transaction]:
        """Lock, load, yield a `Transaction`, then write its tasks and events if it changed any.

        `redact` is passed to the transaction, to keep a value out of the events it records.
        With `write` False nothing is written however the transaction ends: a dry run, whose new
        ids are previewed without moving the clone's id mark.

        Args:
            actor: Who makes the change; stamped on every event.
            now: Gives the time stamped on every event; replaced in tests.
            redact: Rewrites the before and after of each change; None keeps them as they are.
            write: Write the changes when the block ends without raising; False for a dry run.

        Yields:
            The transaction, holding the tasks to read and change.
        """
        self.ensure_writable()
        with self.locked():
            tx = Transaction(self._read_tasks(), actor, now, redact)
            tx.run = open_run_id(self.load_runs())
            tx.ids = self.ids if write else self.ids.preview()
            try:
                yield tx
            except BaseException:
                logger.debug("transaction rolled back; {} event(s) discarded", len(tx.events))
                raise
            else:
                if write:
                    self._commit(tx)
                else:
                    logger.debug("dry run; {} event(s) discarded", len(tx.events))

    def _commit(self, tx: Transaction) -> None:
        """Write a transaction that changed anything, then run `on_commit`; the caller holds the lock."""
        if not tx.events:
            return
        if any(task.status_since is None for task in tx.tasks.values()):
            # A store older than `status_since`: fill it in once, from the log, on this write.
            events = [*self.load_events(), *tx.events]
            tx.tasks.update(filled_status_since(tx.tasks, events))
        config_text = planned_config_text(self.paths.config, data_features_used(tx.tasks.values()))
        if config_text is not None:
            atomic_write_text(self.paths.config, config_text)
        atomic_write_text(self.paths.tasks, serialize_tasks(tx.tasks.values()))
        self.append_events(tx.events)
        if self.on_commit is not None:
            self.on_commit(tx.tasks)
