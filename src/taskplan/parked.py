"""What parked means for a task and for the Parked milestone, read from the tasks alone.

A parked task carries a `Parked` record (docs/spec-parked.md): it is triaged and deliberately not
now, so nothing hands it out or counts it. Every parked task sits under the Parked milestone, the
open milestone tagged `parked`; `find_parked` picks the one in use (the lowest id), and
`inbox.ensure_parked` creates it when it is missing. `parked_dependencies` and
`unparked_dependents` are the two sides of the one rule: an open task that is not parked never
depends on a parked one. `parking.py` keeps the rule as it parks and unparks. The Parked milestone
itself is a holding place, never a parent of unparked work (`refuse_parked_parent`) nor anyone's
dependency (`refuse_parked_dependencies`), and it is never emptied by cancelling it
(`refuse_cancelling_parked`).
"""

from collections.abc import Iterable, Mapping

from .errors import ErrorCode, TpError
from .models import CLOSED, Kind, Task, id_sort_key

PARKED_TAG = "parked"
PARKED_TITLE = "Parked"


def is_parked(task: Task) -> bool:
    """Return True when `task` is parked.

    Args:
        task: The task to test.

    Returns:
        Whether it carries a parked record.
    """
    return task.parked is not None


def is_parked_milestone(task: Task) -> bool:
    """Return True when `task` is a milestone tagged as the Parked milestone.

    Args:
        task: The task to test.

    Returns:
        Whether it is a milestone carrying the `parked` tag.
    """
    return task.kind is Kind.milestone and PARKED_TAG in task.tags


def _id_key(task: Task) -> tuple[str, int]:
    """Return the sort key of `task`: its id, numerically."""
    return id_sort_key(task.id)


def open_parked_milestones(tasks: Mapping[str, Task]) -> list[Task]:
    """Return every open Parked milestone, lowest id first.

    Args:
        tasks: Every task, by id.

    Returns:
        The open milestones tagged `parked`, in id order.
    """
    found = [
        task for task in tasks.values() if is_parked_milestone(task) and task.status not in CLOSED
    ]
    return sorted(found, key=_id_key)


def find_parked(tasks: Mapping[str, Task]) -> Task | None:
    """Return the open Parked milestone with the lowest id, or None when there is none.

    Args:
        tasks: Every task, by id.

    Returns:
        The Parked milestone in use, or None.
    """
    found = open_parked_milestones(tasks)
    return found[0] if found else None


def parked_dependencies(task: Task, tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids `task` depends on that are parked, in dependency order.

    Args:
        task: The task whose dependencies are checked.
        tasks: Every task, by id.

    Returns:
        The ids of its parked dependencies.
    """
    found: list[str] = []
    for dep_id in task.depends_on:
        dep = tasks.get(dep_id)
        if dep is not None and is_parked(dep):
            found.append(dep_id)
    return found


def unparked_dependents(task_id: str, tasks: Mapping[str, Task]) -> list[str]:
    """Return the open tasks, not parked, that depend on `task_id`, in id order.

    Args:
        task_id: The task depended on.
        tasks: Every task, by id.

    Returns:
        The ids of its open, unparked dependents.
    """
    found = [
        task
        for task in tasks.values()
        if task_id in task.depends_on and task.status not in CLOSED and not is_parked(task)
    ]
    return [task.id for task in sorted(found, key=_id_key)]


def refuse_parked_dependencies(
    task: Task, dep_ids: Iterable[str], tasks: Mapping[str, Task]
) -> None:
    """Raise when `task` would depend on the Parked milestone, or, open and unparked, on parked work.

    Args:
        task: The task gaining the dependencies.
        dep_ids: The dependencies to check.
        tasks: Every task, by id.

    Raises:
        TpError: `E_VALIDATION` naming the Parked milestone or the parked dependencies.
    """
    named = list(dep_ids)
    holding = [dep_id for dep_id in named if dep_id in tasks and is_parked_milestone(tasks[dep_id])]
    if holding:
        raise TpError(
            ErrorCode.E_VALIDATION,
            f"{holding[0]} is the Parked milestone; it never closes, so nothing can depend on it",
            details={"id": task.id, "parked": holding},
            hint="depend on the task itself, once it is unparked",
        )
    if is_parked(task) or task.status in CLOSED:
        return
    parked = [dep_id for dep_id in named if dep_id in tasks and is_parked(tasks[dep_id])]
    if not parked:
        return
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"{', '.join(parked)} is parked; {task.id} cannot depend on it",
        details={"id": task.id, "parked": parked},
        hint=f"bring it back first with `tp plan unpark {parked[0]}`, or park {task.id} too",
    )


def refuse_parked_parent(task: Task, parent: Task) -> None:
    """Raise when `task` would sit under the Parked milestone without being parked.

    Args:
        task: The task gaining `parent`.
        parent: Its new parent.

    Raises:
        TpError: `E_VALIDATION` when `parent` is the Parked milestone and `task` is not parked.
    """
    if not is_parked_milestone(parent) or is_parked(task):
        return
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"{parent.id} is the Parked milestone; only parked work goes under it",
        details={"id": task.id, "parent": parent.id},
        hint=f"park it with `tp plan park {task.id} --reason TEXT`, or add it with `tp task add --park`",
    )


def refuse_cancelling_parked(task: Task, tasks: Mapping[str, Task]) -> None:
    """Raise when `task` is the Parked milestone and still holds open work.

    Args:
        task: The task being cancelled.
        tasks: Every task, by id.

    Raises:
        TpError: `E_VALIDATION` naming the open tasks still under it.
    """
    if not is_parked_milestone(task):
        return
    held = [
        child for child in tasks.values() if child.parent == task.id and child.status not in CLOSED
    ]
    if not held:
        return
    ids = [child.id for child in sorted(held, key=_id_key)]
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"{task.id} is the Parked milestone and still holds {', '.join(ids)}",
        details={"id": task.id, "children": ids},
        hint=f"unpark or cancel them first, e.g. `tp plan unpark {ids[0]}`",
    )
