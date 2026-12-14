"""Waits on other projects: each `waits_on` entry resolved to a state, and what follows from it.

`WaitReader.state_of` resolves one entry, such as `api:T-0012`, reading each project's committed
plan once per command (`remote.read_committed`). An entry is `done` only when the task is done on
the project's `main_ref`; otherwise it is `open` (with the task's status), `missing` (the project
reads, the id is not there) or `unavailable` (the project cannot be read on this host).

From those states:

- `unsatisfied` maps each open task to its waits that are not done. Its keys are the `held` set
  the readiness functions (`transitions.is_ready`, `queries`) take, and its descriptions are what
  `tp status` lists as waiting on other projects.
- `refuse_unsatisfied` is the check `tp task start` and `tp task done` make, as they do for `depends_on`.
- `check_new_waits` vets entries before `tp task add --wait` or `tp task edit --add-wait` stores them: not
  this store's own project, allowed by visibility (`visibility.check_wait`), and present in the
  project's working tree. An unavailable project is accepted with a warning.
- `wait_problems` is what `tp store check` adds, as errors and warnings.
"""

import dataclasses
from collections.abc import Callable, Iterable, Mapping
from typing import Literal

from loguru import logger

from .errors import ErrorCode, TpError
from .graph import Problem
from .models import CLOSED, Status, Task
from .projects import split_qualified
from .remote import Committed, Unavailable, read_committed, working_ids
from .visibility import Visibility, check_wait, may_name

type WaitStateName = Literal["done", "open", "missing", "unavailable"]
type ReadCommitted = Callable[[str], Committed | Unavailable]
type ReadIds = Callable[[str], set[str] | Unavailable]


@dataclasses.dataclass(frozen=True)
class WaitState:
    """One `waits_on` entry as this host sees it."""

    entry: str
    project: str
    id: str
    state: WaitStateName
    status: str | None = None
    detail: str | None = None

    @property
    def satisfied(self) -> bool:
        """Return True when the task is done on its project's `main_ref`."""
        return self.state == "done"

    def describe(self) -> str:
        """Return the entry and its state for a person, e.g. `api:T-0012 (open: doing)`.

        Returns:
            The entry followed by its state in brackets.
        """
        if self.state == "open":
            return f"{self.entry} (open: {self.status})"
        if self.state == "unavailable":
            return f"{self.entry} (unavailable: {self.detail})"
        return f"{self.entry} ({self.state})"


class WaitReader:
    """Resolves `waits_on` entries, reading each project at most once."""

    def __init__(self, read: ReadCommitted = read_committed) -> None:
        """Read projects with `read`; `remote.read_committed` unless a test passes another.

        Args:
            read: Reads a project's committed state by name.
        """
        self._read = read
        self._seen: dict[str, Committed | Unavailable] = {}

    def project(self, name: str) -> Committed | Unavailable:
        """Return project `name` as its `main_ref` holds it, reading it on first use.

        Args:
            name: The project's name.

        Returns:
            The committed state, or why it is unavailable.
        """
        if name not in self._seen:
            self._seen[name] = self._read(name)
        return self._seen[name]

    def state_of(self, entry: str) -> WaitState:
        """Return the state of one entry, such as `api:T-0012`.

        Args:
            entry: A qualified task id.

        Returns:
            Whether the task is done, open, missing, or its project unavailable.
        """
        qualified = split_qualified(entry)
        project = qualified.project or ""
        found = self.project(project)
        if isinstance(found, Unavailable):
            return WaitState(entry, project, qualified.id, "unavailable", detail=found.reason)
        status = found.statuses.get(qualified.id)
        if status is None:
            detail = f"no {qualified.id} on {found.main_ref}"
            return WaitState(entry, project, qualified.id, "missing", detail=detail)
        if status is Status.done:
            return WaitState(entry, project, qualified.id, "done", status=str(status))
        return WaitState(entry, project, qualified.id, "open", status=str(status))

    def visibility_of(self, name: str) -> Visibility | None:
        """Return project `name`'s committed visibility; None when it cannot be read.

        Args:
            name: The project's name.

        Returns:
            The visibility, or `None` when the project cannot be read.
        """
        found = self.project(name)
        return found.visibility if isinstance(found, Committed) else None


def unsatisfied(tasks: Iterable[Task], reader: WaitReader) -> dict[str, list[WaitState]]:
    """Return each open task's waits that are not done, keyed by task id.

    Args:
        tasks: The tasks to check.
        reader: Resolves each `waits_on` entry.

    Returns:
        The unsatisfied waits of each held task; tasks with none are left out.
    """
    held: dict[str, list[WaitState]] = {}
    for task in tasks:
        if task.status in CLOSED or not task.waits_on:
            continue
        pending: list[WaitState] = []
        for entry in task.waits_on:
            state = reader.state_of(entry)
            if not state.satisfied:
                pending.append(state)
        if pending:
            held[task.id] = pending
    return held


def describe_waiting(held: Mapping[str, list[WaitState]]) -> dict[str, list[str]]:
    """Return each held task's unsatisfied waits as text, for `tp status`.

    Args:
        held: The unsatisfied waits by task id, from `unsatisfied`.

    Returns:
        Each wait described for a person, by task id.
    """
    described: dict[str, list[str]] = {}
    for task_id, states in held.items():
        described[task_id] = [state.describe() for state in states]
    return described


def held_entries(held: Mapping[str, list[WaitState]]) -> dict[str, list[str]]:
    """Return each held task's unsatisfied waits as qualified ids, such as `api:T-0012`.

    Args:
        held: The unsatisfied waits by task id, from `unsatisfied`.

    Returns:
        The qualified ids by task id.
    """
    entries: dict[str, list[str]] = {}
    for task_id, states in held.items():
        entries[task_id] = [state.entry for state in states]
    return entries


def refuse_waiting(
    tasks: Iterable[Task], task_id: str, reader: WaitReader, *, force: bool = False
) -> None:
    """Raise `E_DEPS_NOT_DONE` while task `task_id` waits on another project, unless `force`.

    An id that names no task passes: the command's own lookup reports it.

    Args:
        tasks: The tasks to search for `task_id`.
        task_id: The task about to be acted on.
        reader: Resolves each `waits_on` entry.
        force: Skip the check.

    Raises:
        TpError: `E_DEPS_NOT_DONE` when the task waits on an entry that is not done.
    """  # noqa: DOC502 - the error is raised by `refuse_unsatisfied`, which this calls
    for task in tasks:
        if task.id == task_id:
            refuse_unsatisfied(task, reader, force=force)
            return


def unsatisfied_refusal(task: Task, pending: list[WaitState]) -> TpError:
    """Return the `E_DEPS_NOT_DONE` error for a task whose waits are not done.

    The hint names the way out besides finishing the work: dropping the wait, as written for the
    first entry not done.

    Args:
        task: The task about to be acted on.
        pending: The waits that are not done; at least one.

    Returns:
        The refusal error.
    """
    drop = f"`tp task edit {task.id} --rm-wait {pending[0].entry}`"
    hint = (
        f"each must be done on its project's main_ref; `tp task show {task.id}` lists the state of "
        f"each, and {drop} drops a wait"
    )
    return TpError(
        ErrorCode.E_DEPS_NOT_DONE,
        f"{task.id} waits on {', '.join(state.describe() for state in pending)}",
        details={"id": task.id, "pending": [dataclasses.asdict(state) for state in pending]},
        hint=hint,
    )


def refuse_unsatisfied(task: Task, reader: WaitReader, *, force: bool = False) -> None:
    """Raise `E_DEPS_NOT_DONE` while any of `task`'s waits is not done, unless `force`.

    Args:
        task: The task about to be acted on.
        reader: Resolves each `waits_on` entry.
        force: Skip the check.

    Raises:
        TpError: `E_DEPS_NOT_DONE` when any wait is not done.
    """  # noqa: DOC501, DOC502 - ruff reads `raise unsatisfied_refusal(...)` as a class
    if force or not task.waits_on:
        return
    pending = unsatisfied([task], reader).get(task.id, [])
    if not pending:
        return
    raise unsatisfied_refusal(task, pending)


@dataclasses.dataclass(frozen=True)
class WaitContext:
    """What vetting a wait needs to know about the store that would hold it."""

    own_project: str | None
    visibility: Visibility


def _check_new_wait(
    entry: str, context: WaitContext, reader: WaitReader, read_ids: ReadIds
) -> None:
    """Raise unless one entry may be stored; warn when its project cannot be read here.

    Args:
        entry: The qualified id to vet.
        context: The store that would hold the wait.
        reader: Resolves each project's visibility.
        read_ids: Reads the task ids of a project.

    Raises:
        TpError: `E_USAGE` when the entry names no project or this store's own; `E_NOT_FOUND` when
            the project has no such task.
    """
    qualified = split_qualified(entry)
    if qualified.project is None:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{entry!r} does not name a project and a task",
            hint="write it as project:ID, e.g. api:T-0012",
        )
    project = qualified.project
    if project == context.own_project:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{entry} names this store's own project",
            hint=f"use --dep {qualified.id} for a task in the same store",
        )
    check_wait(context.visibility, project, reader.visibility_of(project))
    ids = read_ids(project)
    if isinstance(ids, Unavailable):
        logger.warning(
            "{} cannot be read on this host ({}); waiting on it anyway", entry, ids.reason
        )
        return
    if qualified.id not in ids:
        raise TpError(
            ErrorCode.E_NOT_FOUND,
            f"project {project} has no task {qualified.id}",
            details={"project": project, "id": qualified.id},
            hint=f"list its tasks with `tp --project {project} list`",
        )


def check_new_waits(
    entries: Iterable[str],
    context: WaitContext,
    reader: WaitReader,
    read_ids: ReadIds = working_ids,
) -> None:
    """Raise unless every entry may be stored by a store described by `context`.

    Args:
        entries: The qualified ids to vet.
        context: The store that would hold the waits.
        reader: Resolves each project's visibility.
        read_ids: Reads the task ids of a project.
    """
    for entry in entries:
        _check_new_wait(entry, context, reader, read_ids)


def _entry_problems(
    task: Task, entry: str, context: WaitContext, reader: WaitReader, read_ids: ReadIds
) -> tuple[list[Problem], list[Problem]]:
    """Return the errors and warnings `tp store check` finds in one entry of `task`."""
    project = split_qualified(entry).project or ""
    if project == context.own_project:
        message = f"{task.id} waits on {entry} in its own project; use depends_on"
        return [Problem("waits-on-self", task.id, message)], []
    if not may_name(context.visibility, reader.visibility_of(project)):
        message = f"{task.id} waits on {entry}, but this public store may name only public projects"
        return [Problem("waits-on-visibility", task.id, message)], []
    ids = read_ids(project)
    if isinstance(ids, Unavailable):
        message = f"{task.id} waits on {entry}, which cannot be read here: {ids.reason}"
        return [], [Problem("waits-on-unavailable", task.id, message)]
    if split_qualified(entry).id not in ids:
        message = f"{task.id} waits on {entry}, which project {project} does not have"
        return [Problem("waits-on-missing", task.id, message)], []
    return [], []


def wait_problems(
    tasks: Iterable[Task],
    context: WaitContext,
    reader: WaitReader,
    read_ids: ReadIds = working_ids,
) -> tuple[list[Problem], list[Problem]]:
    """Return the errors and the warnings `tp store check` reports for every task's waits.

    Args:
        tasks: The tasks to check.
        context: The store that holds the waits.
        reader: Resolves each project's visibility.
        read_ids: Reads the task ids of a project.

    Returns:
        The errors, then the warnings.
    """
    errors: list[Problem] = []
    warnings: list[Problem] = []
    for task in tasks:
        for entry in task.waits_on:
            found_errors, found_warnings = _entry_problems(task, entry, context, reader, read_ids)
            errors.extend(found_errors)
            warnings.extend(found_warnings)
    return errors, warnings
