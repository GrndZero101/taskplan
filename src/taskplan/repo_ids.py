"""Ids allocated per clone, not per checkout: a high-water mark per prefix in git's common directory.

Every worktree and branch of a clone shares the git common directory, so a mark kept there,
`<git-common-dir>/taskplan/ids.json`, keeps two checkouts of one clone from handing out one id
twice. The file holds a mark per store, keyed by the store's `.plan/` path in the repository:
`{"version": 1, "stores": {".plan/": {"T": 92, "M": 16}}}`.

Flow of `CloneIds.reserve(prefixes, existing)`, which `Transaction.allocate_ids`,
`DocStore.create` and `runs.start_run` call:

1. `locate` asks git for the worktree's top level and the common directory. Outside a repository,
   or without git, `reserve` numbers ids from `existing` alone (`local_ids`), as 0.9.0 did.
2. Under the file lock beside the mark (`ids.json.lock`), `read_stores` loads the file. The first
   time a store is seen, its marks are seeded (`seed_marks`): the highest id of each prefix on every
   local branch tip (`git show <branch>:.plan/tasks.jsonl`) and in every worktree's copy on disk
   (`git worktree list`). What cannot be read is logged and skipped (`ids_in`).
3. `number_ids` gives each wanted prefix the next number past the larger of the store's highest id
   and the mark, consecutively for a block, so a bulk add reserves all its ids under one lock. The
   new marks are written back (`write_stores`), unless the source is a `preview` for a dry run.

`CloneIds.catch_up`, which `tp store renumber` calls before it allocates, re-runs that scan
(`scan_marks`) over the remote-tracking refs too, and raises the store's marks, never lowering
them (`raised_marks`): ids another clone handed out, which a fetch brought in, are then skipped.
"""

import contextlib
import dataclasses
import json
import subprocess
from collections.abc import Generator, Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Protocol

from filelock import FileLock, Timeout
from loguru import logger

from .atomic import atomic_write_text
from .changes import plan_prefix
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git
from .models import format_id, id_number, id_sort_key

MARK_DIR = "taskplan"
MARK_FILE = "ids.json"
MARK_VERSION = 1
TASKS_FILE = "tasks.jsonl"
DEFAULT_LOCK_TIMEOUT = 10.0
# `git worktree list --porcelain` starts each worktree's block with this.
WORKTREE_LINE = "worktree "
OUTPUT_TAIL = 500
# The refs a store's first id is seeded from, and those `CloneIds.catch_up` reads as well.
SEED_REFS = ("refs/heads/",)
CATCH_UP_REFS = ("refs/heads/", "refs/remotes/")

# The highest number handed out, per id prefix.
type Marks = dict[str, int]


class IdSource(Protocol):
    """Hands out new ids: one per wanted prefix, past the ids already in use."""

    def reserve(self, prefixes: Sequence[str], existing: Iterable[str]) -> list[str]:
        """Return a new id for each of `prefixes`, in order.

        Args:
            prefixes: The prefix of each id wanted; a prefix named twice gets two ids.
            existing: The ids the store already holds.

        Returns:
            The new ids, one per entry of `prefixes`.
        """
        ...

    def preview(self) -> IdSource:
        """Return a source numbering ids the same way that records nothing: for a dry run.

        Returns:
            The previewing source.
        """
        ...


@dataclasses.dataclass(frozen=True)
class Clone:
    """Where a store sits in its clone: the worktree, the shared git directory, the store's path."""

    top: Path
    common_dir: Path
    # The store's `.plan/` relative to `top`: `/`-separated, ending in `/`. Keys its marks.
    store_key: str

    @property
    def mark_file(self) -> Path:
        """Return the mark file, `<git-common-dir>/taskplan/ids.json`.

        Returns:
            The path; the file may not exist yet.
        """
        return self.common_dir / MARK_DIR / MARK_FILE

    @property
    def tasks_spec(self) -> str:
        """Return the store's `tasks.jsonl` relative to a worktree's top, `/`-separated.

        Returns:
            The path, such as `.plan/tasks.jsonl`.
        """
        return f"{self.store_key}{TASKS_FILE}"


def highest(existing: Iterable[str], prefix: str) -> int:
    """Return the highest number among the ids carrying `prefix`; 0 when there is none.

    Args:
        existing: The ids to look through.
        prefix: The id prefix, such as `T`.

    Returns:
        The highest number.
    """
    top = 0
    for item_id in existing:
        number = id_number(item_id, prefix)
        if number is not None and number > top:
            top = number
    return top


def number_ids(prefixes: Sequence[str], floors: Mapping[str, int]) -> tuple[list[str], Marks]:
    """Return an id for each prefix past its floor, consecutively within a prefix.

    Args:
        prefixes: The prefix of each id wanted, in order.
        floors: The number each prefix must go past.

    Returns:
        The new ids, in order, and the last number given to each prefix.
    """
    last: Marks = {}
    ids: list[str] = []
    for prefix in prefixes:
        number = last.get(prefix, floors.get(prefix, 0)) + 1
        last[prefix] = number
        ids.append(format_id(prefix, number))
    return ids, last


def local_ids(prefixes: Sequence[str], existing: Iterable[str]) -> list[str]:
    """Return a new id for each prefix, past the highest in `existing` alone: 0.9.0's numbering.

    Args:
        prefixes: The prefix of each id wanted, in order.
        existing: The ids the store already holds.

    Returns:
        The new ids, in order.
    """
    seen = list(existing)
    floors = {prefix: highest(seen, prefix) for prefix in prefixes}
    ids, _ = number_ids(prefixes, floors)
    return ids


@dataclasses.dataclass(frozen=True)
class LocalIds:
    """Ids numbered from the store alone, as before 0.10.0."""

    def reserve(self, prefixes: Sequence[str], existing: Iterable[str]) -> list[str]:
        """Return a new id for each of `prefixes`, past the highest in `existing`.

        Args:
            prefixes: The prefix of each id wanted, in order.
            existing: The ids the store already holds.

        Returns:
            The new ids, in order.
        """
        return local_ids(prefixes, existing)

    def preview(self) -> LocalIds:
        """Return this source, which records nothing anyway.

        Returns:
            This source.
        """
        return self


def _tail(result: subprocess.CompletedProcess[str] | None) -> str:
    """Return the end of git's combined output, or why there is none."""
    if result is None:
        return "git is not installed"
    return (result.stderr + result.stdout).strip()[-OUTPUT_TAIL:] or "no output"


def locate(root: Path, run: Runner = subprocess.run) -> Clone | None:
    """Return where the store under `root` sits in its clone; None outside git or without it.

    Args:
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The clone, or None.
    """
    result = run_git(root, ["rev-parse", "--show-toplevel", "--git-common-dir"], run)
    if result is None or result.returncode != 0:
        logger.debug("ids are numbered from the store alone: {}", _tail(result))
        return None
    lines = result.stdout.splitlines()
    if len(lines) != 2:  # noqa: PLR2004 - one line per question asked
        logger.debug("ids are numbered from the store alone: git said {!r}", result.stdout)
        return None
    top = Path(lines[0])
    common_dir = Path(lines[1])
    if not common_dir.is_absolute():
        common_dir = root / common_dir
    return Clone(top, common_dir.resolve(), plan_prefix(top, root))


def ids_in(text: str, source: str) -> list[str]:
    """Return the `id` of every line of a `tasks.jsonl` text; a line that is not JSON is logged.

    Args:
        text: The file's text.
        source: Where the text came from, named in the log.

    Returns:
        The ids, in file order.
    """
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            logger.info("skipped {}:{} while seeding ids, not JSON: {}", source, number, exc)
            continue
        item_id = data.get("id") if isinstance(data, dict) else None
        if isinstance(item_id, str):
            found.append(item_id)
    return found


def _ref_texts(clone: Clone, run: Runner, namespaces: Sequence[str]) -> list[tuple[str, str]]:
    """Return the `tasks.jsonl` at each ref under `namespaces`, named; log and skip one without."""
    refs = run_git(clone.top, ["for-each-ref", "--format=%(refname)", *namespaces], run)
    if refs is None or refs.returncode != 0:
        logger.info("skipped {} while reading ids: {}", ", ".join(namespaces), _tail(refs))
        return []
    texts: list[tuple[str, str]] = []
    for ref in refs.stdout.splitlines():
        spec = f"{ref}:{clone.tasks_spec}"
        shown = run_git(clone.top, ["show", spec], run)
        if shown is None or shown.returncode != 0:
            logger.info("skipped {} while reading ids: {}", spec, _tail(shown))
            continue
        texts.append((spec, shown.stdout))
    return texts


def _worktree_texts(clone: Clone, run: Runner) -> list[tuple[str, str]]:
    """Return each worktree's `tasks.jsonl` on disk, named; log and skip one that cannot be read."""
    listed = run_git(clone.top, ["worktree", "list", "--porcelain"], run)
    if listed is None or listed.returncode != 0:
        logger.info("skipped the worktrees while seeding ids: {}", _tail(listed))
        return []
    relative = PurePosixPath(clone.tasks_spec).parts
    texts: list[tuple[str, str]] = []
    for line in listed.stdout.splitlines():
        if not line.startswith(WORKTREE_LINE):
            continue
        path = Path(line.removeprefix(WORKTREE_LINE)).joinpath(*relative)
        try:
            texts.append((str(path), path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as exc:
            logger.info("skipped {} while reading ids: {}", path, exc)
    return texts


def _raise_marks(marks: Marks, ids: Iterable[str]) -> None:
    """Raise each prefix's mark in `marks` to the highest of `ids` carrying it."""
    for item_id in ids:
        prefix, number = id_sort_key(item_id)
        if number > marks.get(prefix, 0):
            marks[prefix] = number


def scan_marks(
    clone: Clone, namespaces: Sequence[str] = SEED_REFS, run: Runner = subprocess.run
) -> Marks:
    """Return the highest id of each prefix at every ref under `namespaces` and in every worktree.

    Best effort: a ref without the store, a worktree gone from disk or a line that is not JSON
    is logged and skipped.

    Args:
        clone: Where the store sits in its clone.
        namespaces: The ref namespaces to read the store at, such as `refs/heads/`.
        run: Runs git; replaced in tests.

    Returns:
        The marks, per prefix.
    """
    marks: Marks = {}
    sources = [*_ref_texts(clone, run, namespaces), *_worktree_texts(clone, run)]
    for source, text in sources:
        _raise_marks(marks, ids_in(text, source))
    logger.debug("read the id marks from {} source(s): {}", len(sources), marks)
    return marks


def seed_marks(clone: Clone, run: Runner = subprocess.run) -> Marks:
    """Return the highest id of each prefix on every local branch tip and in every worktree.

    What a store's marks start from the first time the clone hands it an id. Best effort, as
    `scan_marks` is.

    Args:
        clone: Where the store sits in its clone.
        run: Runs git; replaced in tests.

    Returns:
        The marks, per prefix.
    """
    return scan_marks(clone, SEED_REFS, run)


def raised_marks(marks: Mapping[str, int], seen: Mapping[str, int]) -> Marks:
    """Return `marks` raised, never lowered, to each prefix's number in `seen`.

    Args:
        marks: The marks held now.
        seen: The highest numbers found, per prefix.

    Returns:
        A new mapping: for each prefix, the larger of the two.
    """
    raised: Marks = dict(marks)
    for prefix, number in seen.items():
        if number > raised.get(prefix, 0):
            raised[prefix] = number
    return raised


def _mark_error(clone: Clone, exc: OSError) -> TpError:
    """Return the error for a mark file that cannot be read or written."""
    return TpError(
        ErrorCode.E_GIT,
        f"cannot keep the id mark in {clone.mark_file}: {exc}",
        details={"path": str(clone.mark_file)},
        hint="check the git directory is writable",
    )


def _marks_in(raw: Mapping[object, object]) -> Marks:
    """Return the well-formed `prefix: number` entries of one store's marks."""
    marks: Marks = {}
    for prefix, number in raw.items():
        if isinstance(prefix, str) and isinstance(number, int) and not isinstance(number, bool):
            marks[prefix] = number
    return marks


def read_stores(path: Path) -> dict[str, Marks]:
    """Return the marks of every store in the mark file; none when it is missing or unreadable.

    An unreadable file is logged, and every store in it is then seeded afresh.

    Args:
        path: The mark file.

    Returns:
        Each store's marks, keyed by its `.plan/` path in the repository.
    """
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("cannot read {}; seeding the id marks afresh: {}", path, exc)
        return {}
    stores = data.get("stores") if isinstance(data, dict) else None
    if not isinstance(stores, dict):
        logger.warning("{} holds no stores; seeding the id marks afresh", path)
        return {}
    found: dict[str, Marks] = {}
    for key, marks in stores.items():
        if isinstance(key, str) and isinstance(marks, dict):
            found[key] = _marks_in(marks)
    return found


def write_stores(path: Path, stores: Mapping[str, Marks]) -> None:
    """Write every store's marks to the mark file, atomically.

    Args:
        path: The mark file.
        stores: Each store's marks, keyed by its `.plan/` path in the repository.
    """
    data = {"version": MARK_VERSION, "stores": dict(stores)}
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


@contextlib.contextmanager
def _mark_lock(path: Path, timeout: float) -> Generator[None]:
    """Hold the lock beside the mark file, raising `E_LOCKED` if another process keeps it.

    Raises:
        TpError: `E_LOCKED` when the lock is not free within `timeout`.
    """
    lock_path = path.with_name(f"{path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(lock_path, timeout=timeout)
    try:
        lock.acquire()
    except Timeout as exc:
        raise TpError(
            ErrorCode.E_LOCKED,
            f"{lock_path} is held by another process ({exc})",
            details={"lock": str(lock_path), "timeout_s": timeout},
            hint="wait for the other tp command to finish; delete the lock file only if none runs",
        ) from exc
    try:
        yield
    finally:
        lock.release()


@dataclasses.dataclass(frozen=True)
class CloneIds:
    """Ids numbered per clone, past the mark in the git common directory; per store outside git.

    `root` holds the store's `.plan/`; `run` runs git; `timeout` is how long to wait for the
    mark's lock. With `record` False the mark is read, never written: a preview for a dry run.
    """

    root: Path
    run: Runner = subprocess.run
    timeout: float = DEFAULT_LOCK_TIMEOUT
    record: bool = True

    def preview(self) -> CloneIds:
        """Return a source numbering ids the same way that never writes the mark.

        Returns:
            The previewing source.
        """
        return dataclasses.replace(self, record=False)

    def reserve(self, prefixes: Sequence[str], existing: Iterable[str]) -> list[str]:
        """Return a new id for each of `prefixes`, past the store and the clone's mark.

        The whole block is numbered, and the mark moved past it, under one lock. Outside a git
        repository, or without git, the ids are numbered from `existing` alone.

        Args:
            prefixes: The prefix of each id wanted, in order; a prefix named twice gets two ids.
            existing: The ids the store already holds.

        Returns:
            The new ids, in order.

        Raises:
            TpError: `E_LOCKED` when the mark's lock stays held; `E_GIT` when the mark cannot be
                written.
        """  # noqa: DOC501, DOC502 - ruff reads `raise _mark_error(...)` as a class; it's TpError
        seen = list(existing)
        if not prefixes:
            return []
        clone = locate(self.root, self.run)
        if clone is None:
            return local_ids(prefixes, seen)
        try:
            return self._reserve_in(clone, prefixes, seen)
        except OSError as exc:
            raise _mark_error(clone, exc) from exc

    def catch_up(self) -> Marks:
        """Raise the store's mark to the highest id of each prefix anywhere in the clone.

        Reads the store at every local branch tip and every remote-tracking ref, and every
        worktree's copy on disk: ids another clone handed out, fetched but never seen by this
        clone's mark. The mark is raised, never lowered, and not written by a preview. Best
        effort, as seeding is: an unreadable source is logged and skipped. Outside a git
        repository, or without git, it does nothing.

        Returns:
            The store's marks after, per prefix; empty outside git.

        Raises:
            TpError: `E_LOCKED` when the mark's lock stays held; `E_GIT` when the mark cannot be
                written.
        """  # noqa: DOC501, DOC502 - ruff reads `raise _mark_error(...)` as a class; it's TpError
        clone = locate(self.root, self.run)
        if clone is None:
            return {}
        try:
            return self._catch_up_in(clone)
        except OSError as exc:
            raise _mark_error(clone, exc) from exc

    def _catch_up_in(self, clone: Clone) -> Marks:
        """Return the store's marks raised to what the clone holds, writing them; under the lock."""
        with _mark_lock(clone.mark_file, self.timeout):
            stores = read_stores(clone.mark_file)
            held = stores.get(clone.store_key, {})
            marks = raised_marks(held, scan_marks(clone, CATCH_UP_REFS, self.run))
            if self.record and marks != held:
                stores[clone.store_key] = marks
                write_stores(clone.mark_file, stores)
        return marks

    def _reserve_in(self, clone: Clone, prefixes: Sequence[str], seen: list[str]) -> list[str]:
        """Return the ids past the store and the mark, moving the mark; under the mark's lock."""
        with _mark_lock(clone.mark_file, self.timeout):
            stores = read_stores(clone.mark_file)
            marks = stores.get(clone.store_key)
            if marks is None:
                marks = seed_marks(clone, self.run)
            floors = {
                prefix: max(highest(seen, prefix), marks.get(prefix, 0)) for prefix in prefixes
            }
            ids, last = number_ids(prefixes, floors)
            if self.record:
                stores[clone.store_key] = {**marks, **last}
                write_stores(clone.mark_file, stores)
        return ids
