"""Parking and unparking tasks, keeping the rule that no open task depends on a parked one.

Flow of `park`: `_require_reason`, then `_check_parkable` on the task. `_closure` walks its open,
unparked dependents (`parked.unparked_dependents`); without `with_dependents` any of them refuses
(`_dependents_refusal`), and with it each must be parkable too. `inbox.ensure_parked` finds or
creates the Parked milestone, and `_park_one` moves each task under it.

Flow of `unpark`: `_check_unparkable`, then `_closure` walks the task's parked dependencies
(`parked.parked_dependencies`); without `with_dependencies` any of them refuses
(`_dependencies_refusal`). The task's new parent is the one asked for (`_asked_parent`), else its
`from_parent` while that is an open milestone (`_home`), which each unparked dependency gets too.
With neither, the parent is cleared, unless `require_parent` refuses. `_unpark_one` writes each.

docs/spec-parked.md is the design.
"""

import dataclasses
from collections.abc import Callable, Mapping

from .creating import check_parent
from .docs import DocStore
from .errors import ErrorCode, TpError
from .inbox import ensure_inbox, ensure_parked
from .models import CLOSED, PARKABLE, Kind, Note, Parked, Status, Task, id_sort_key
from .parents import ParentMode, milestone_choices
from .parked import is_parked, is_parked_milestone, parked_dependencies, unparked_dependents
from .store import Transaction

UNPARKED_NOTE = "unparked"


@dataclasses.dataclass(frozen=True)
class Holding:
    """What parking needs from the project: the milestone prefix, the docs, `require_parent`."""

    prefix: str
    docs: DocStore
    mode: ParentMode = "off"


@dataclasses.dataclass(frozen=True)
class ParkRequest:
    """`tp plan park ID --reason R [--with-dependents]`."""

    task_id: str
    reason: str | None
    with_dependents: bool = False


@dataclasses.dataclass(frozen=True)
class UnparkRequest:
    """`tp plan unpark ID [--parent M-ID | --inbox] [--with-dependencies]`."""

    task_id: str
    parent: str | None = None
    inbox: bool = False
    with_dependencies: bool = False


@dataclasses.dataclass(frozen=True)
class Moved:
    """The task parked or unparked, and the others that moved with it, in id order."""

    task: Task
    others: list[str]


def _require_reason(reason: str | None) -> str:
    """Return `reason` stripped, or raise `E_USAGE` when it is empty.

    Raises:
        TpError: `E_USAGE` when `reason` is missing or blank.
    """
    text = (reason or "").strip()
    if text:
        return text
    raise TpError(
        ErrorCode.E_USAGE,
        "`tp plan park` needs a reason",
        hint='pass --reason "why", e.g. tp plan park ID --reason "after the first release"',
    )


def _not_parkable_hint(task: Task) -> str:
    """Return what to do instead of parking `task`."""
    if task.kind is Kind.checkpoint:
        return f"a checkpoint is a person's gate; cancel it at a terminal: tp task cancel {task.id}"
    if task.kind is Kind.milestone:
        return "park the milestone's tasks one by one; a milestone is never parked"
    if task.status in CLOSED:
        return "only an open task can be parked"
    return f"it is parked already; tp plan unpark {task.id} brings it back"


def _check_parkable(task: Task) -> None:
    """Raise `E_TRANSITION` unless `task` is an open, unparked task, bug or chore.

    Raises:
        TpError: `E_TRANSITION` naming why it cannot be parked.
    """
    if task.kind in PARKABLE and task.status not in CLOSED and not is_parked(task):
        return
    state = "parked" if is_parked(task) else str(task.status)
    raise TpError(
        ErrorCode.E_TRANSITION,
        f"{task.id} is a {state} {task.kind}; it cannot be parked",
        details={"id": task.id, "kind": str(task.kind), "status": state},
        hint=_not_parkable_hint(task),
    )


def _closure(
    start: str, tasks: Mapping[str, Task], step: Callable[[str, Mapping[str, Task]], list[str]]
) -> list[str]:
    """Return every id `step` reaches from `start`, `start` aside, in id order."""
    found: set[str] = set()
    pending = step(start, tasks)
    while pending:
        current = pending.pop()
        if current in found or current == start:
            continue
        found.add(current)
        pending.extend(step(current, tasks))
    return sorted(found, key=id_sort_key)


def _parked_dependency_ids(task_id: str, tasks: Mapping[str, Task]) -> list[str]:
    """Return the parked dependencies of the task `task_id`."""
    return parked_dependencies(tasks[task_id], tasks)


def _dependents_refusal(task_id: str, dependents: list[str], tasks: Mapping[str, Task]) -> TpError:
    """Return the `E_VALIDATION` error for parking a task open work still depends on."""
    direct = unparked_dependents(task_id, tasks)
    fixes = "; ".join(f"tp task edit {dependent} --rm-dep {task_id}" for dependent in direct)
    return TpError(
        ErrorCode.E_VALIDATION,
        f"{', '.join(direct)} depend(s) on {task_id}; a parked task cannot be a dependency",
        details={"id": task_id, "dependents": dependents},
        hint=f"remap them first ({fixes}), or pass --with-dependents to park them too",
    )


def _park_one(tx: Transaction, task: Task, holding_id: str, reason: str) -> Task:
    """Return `task` moved under the Parked milestone, with `reason` and where it came from."""
    stamp = tx.now()
    record = Parked(ts=stamp, reason=reason, from_parent=task.parent)
    changes: dict[str, object] = {
        "status": Status.todo,
        "blocked_reason": None,
        "needs_decision": False,
        "parent": holding_id,
        "parked": record,
        "notes": [*task.notes, Note(ts=stamp, text=f"parked: {reason}")],
        "updated_at": stamp,
    }
    updated = task.updated(changes)
    tx.replace(updated, "park")
    return updated


def park(tx: Transaction, request: ParkRequest, holding: Holding) -> Moved:
    """Park a task, and with `with_dependents` every open task depending on it, transitively.

    Args:
        tx: The open transaction.
        request: The task, the reason, and whether its dependents are parked too.
        holding: The project's milestone prefix, docs and `require_parent`.

    Returns:
        The parked task, and the dependents parked with it.

    Raises:
        TpError: `E_USAGE` with no reason; `E_TRANSITION` when the task or a dependent cannot be
            parked; `E_VALIDATION` when open work depends on it and `with_dependents` is not set.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _dependents_refusal(...)` as a class; it's TpError
    reason = _require_reason(request.reason)
    task = tx.get(request.task_id)
    _check_parkable(task)
    dependents = _closure(task.id, tx.tasks, unparked_dependents)
    if dependents and not request.with_dependents:
        raise _dependents_refusal(task.id, dependents, tx.tasks)
    for dependent_id in dependents:
        _check_parkable(tx.get(dependent_id))
    parked_milestone = ensure_parked(tx, holding.prefix, holding.docs, tx.now)
    parked = _park_one(tx, task, parked_milestone.id, reason)
    for dependent_id in dependents:
        with_reason = f"parked with {task.id}: {reason}"
        _park_one(tx, tx.get(dependent_id), parked_milestone.id, with_reason)
    return Moved(parked, dependents)


def _check_unparkable(task: Task) -> Parked:
    """Return the parked record of `task`, or raise `E_TRANSITION` when it is not parked.

    Raises:
        TpError: `E_TRANSITION` when `task` is not parked.
    """
    if task.parked is not None:
        return task.parked
    raise TpError(
        ErrorCode.E_TRANSITION,
        f"{task.id} is not parked",
        details={"id": task.id, "status": str(task.status)},
        hint=f'park it with tp plan park {task.id} --reason "why"',
    )


def _dependencies_refusal(
    task: Task, dependencies: list[str], tasks: Mapping[str, Task]
) -> TpError:
    """Return the `E_VALIDATION` error for unparking a task that depends on parked work."""
    first = parked_dependencies(task, tasks)[0]
    return TpError(
        ErrorCode.E_VALIDATION,
        f"{task.id} depends on parked {', '.join(dependencies)}; it cannot be unparked alone",
        details={"id": task.id, "dependencies": dependencies},
        hint=(
            f"unpark {first} first, drop it with tp task edit {task.id} --rm-dep {first}, "
            "or pass --with-dependencies to unpark them too"
        ),
    )


def _open_milestone(parent_id: str | None, tasks: Mapping[str, Task]) -> str | None:
    """Return `parent_id` when it names an open milestone other than the Parked one, else None."""
    found = tasks.get(parent_id) if parent_id is not None else None
    if found is None or found.kind is not Kind.milestone or found.status in CLOSED:
        return None
    return None if is_parked_milestone(found) else found.id


def _no_home_refusal(task: Task, record: Parked, tasks: Mapping[str, Task]) -> TpError:
    """Return the `E_VALIDATION` error for a task with no milestone to go back to."""
    origin = record.from_parent or "no milestone"
    choices = [choice for choice in milestone_choices(tasks) if choice["id"] != task.parent]
    return TpError(
        ErrorCode.E_VALIDATION,
        f"{task.id} came from {origin}, which is not an open milestone; this project requires one",
        details={"id": task.id, "from_parent": record.from_parent, "milestones": choices},
        hint=f"tp plan unpark {task.id} --parent M-ID, or --inbox",
    )


def _home(task: Task, record: Parked, tasks: Mapping[str, Task], mode: ParentMode) -> str | None:
    """Return the milestone `task` goes back to: `from_parent` while open, else none if allowed.

    Raises:
        TpError: `E_VALIDATION` when it has none and `require_parent` is not `off`.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _no_home_refusal(...)` as a class; it's TpError
    home = _open_milestone(record.from_parent, tasks)
    if home is not None or mode == "off":
        return home
    raise _no_home_refusal(task, record, tasks)


def _asked_parent(tx: Transaction, task: Task, request: UnparkRequest, holding: Holding) -> str:
    """Return the parent `--parent` or `--inbox` asks for, once it is a place `task` can go.

    Raises:
        TpError: `E_USAGE` for both, or for the Parked milestone; `E_VALIDATION` from
            `check_parent` for a parent that is not an open milestone.
    """
    if request.inbox and request.parent is not None:
        raise TpError(ErrorCode.E_USAGE, "pass --parent ID or --inbox, not both")
    if request.inbox:
        return ensure_inbox(tx, holding.prefix, holding.docs, tx.now).id
    parent_id = request.parent or ""
    if is_parked_milestone(tx.get(parent_id)):
        msg = f"{parent_id} is the Parked milestone; tp plan unpark takes a task out of it"
        raise TpError(ErrorCode.E_USAGE, msg, hint="pass an open milestone, or --inbox")
    check_parent(task.updated({"parked": None, "parent": parent_id}), tx)
    return parent_id


def _unpark_one(tx: Transaction, task: Task, parent: str | None) -> Task:
    """Return `task` taken out of the Parked milestone, under `parent`."""
    stamp = tx.now()
    changes: dict[str, object] = {
        "parked": None,
        "parent": parent,
        "notes": [*task.notes, Note(ts=stamp, text=UNPARKED_NOTE)],
        "updated_at": stamp,
    }
    updated = task.updated(changes)
    tx.replace(updated, "unpark")
    return updated


def unpark(tx: Transaction, request: UnparkRequest, holding: Holding) -> Moved:
    """Unpark a task, and with `with_dependencies` every parked task it depends on, transitively.

    Args:
        tx: The open transaction.
        request: The task, where it goes, and whether its parked dependencies come back too.
        holding: The project's milestone prefix, docs and `require_parent`.

    Returns:
        The unparked task, and the dependencies unparked with it.

    Raises:
        TpError: `E_TRANSITION` when the task is not parked; `E_VALIDATION` when it depends on
            parked work without `with_dependencies`, or when a task has no milestone to go to
            and `require_parent` asks for one; `E_USAGE` for a parent it cannot take.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _dependencies_refusal(...)` as a class; TpError
    task = tx.get(request.task_id)
    record = _check_unparkable(task)
    dependencies = _closure(task.id, tx.tasks, _parked_dependency_ids)
    if dependencies and not request.with_dependencies:
        raise _dependencies_refusal(task, dependencies, tx.tasks)
    asked = request.inbox or request.parent is not None
    if asked:
        parent = _asked_parent(tx, task, request, holding)
    else:
        parent = _home(task, record, tx.tasks, holding.mode)
    homes: dict[str, str | None] = {}
    for dependency_id in dependencies:
        dependency = tx.get(dependency_id)
        homes[dependency_id] = _home(
            dependency, _check_unparkable(dependency), tx.tasks, holding.mode
        )
    unparked = _unpark_one(tx, task, parent)
    for dependency_id, home in homes.items():
        _unpark_one(tx, tx.get(dependency_id), home)
    return Moved(unparked, dependencies)
