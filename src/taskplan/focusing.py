"""Focus: marking the milestones the owner is driving to completion.

`focus` and `unfocus` change the `focus` field of milestones inside an open transaction, writing a
`focus` or `unfocus` event for each one that changes. Focusing an already focused milestone writes
nothing, so the scope baseline (`scope.py`) is kept. Beyond the views, focus changes one thing:
`queries.ready_tasks` puts a focused milestone's work first within a priority, so `tp task next`
offers it first.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from .errors import ErrorCode, TpError
from .models import CLOSED, Kind, Task, id_sort_key, utc_now
from .store import Transaction


def _check_focusable(task: Task) -> None:
    """Raise `E_USAGE` for a task that is not a milestone, `E_TRANSITION` for a closed one.

    Raises:
        TpError: `E_USAGE` when `task` is not a milestone, `E_TRANSITION` when it is closed.
    """
    if task.kind is not Kind.milestone:
        if task.parent:
            message = f"focus is for milestones; {task.id}'s parent is the milestone to focus"
        else:
            message = f"focus is for milestones; {task.id} is a {task.kind}"
        raise TpError(
            ErrorCode.E_USAGE,
            message,
            details={"id": task.id, "parent": task.parent},
            hint=f"tp plan focus {task.parent}" if task.parent else "tp tree lists the milestones",
        )
    if task.status in CLOSED:
        raise TpError(
            ErrorCode.E_TRANSITION,
            f"{task.id} is {task.status}; only an open milestone can be focused",
            details={"id": task.id, "status": str(task.status)},
            hint=f"reopen it first with `tp task reopen {task.id} --reason TEXT`",
        )


def focus(tx: Transaction, ids: Sequence[str], now: Callable[[], datetime] = utc_now) -> list[str]:
    """Focus each milestone in `ids`; return those that changed. Every id is checked first.

    Args:
        tx: The open transaction.
        ids: The milestone ids to focus.
        now: The clock, replaced in tests.

    Returns:
        The ids that were not focused before, in the order given.
    """
    targets = [tx.get(task_id) for task_id in ids]
    for task in targets:
        _check_focusable(task)
    changed: list[str] = []
    for task in targets:
        if task.focus or task.id in changed:
            continue
        tx.replace(task.updated({"focus": True, "updated_at": now()}), "focus")
        changed.append(task.id)
    return changed


def unfocus(
    tx: Transaction, ids: Sequence[str], now: Callable[[], datetime] = utc_now
) -> list[str]:
    """Clear focus on each task in `ids` that has it; return those that changed.

    Args:
        tx: The open transaction.
        ids: The task ids to unfocus.
        now: The clock, replaced in tests.

    Returns:
        The ids that were focused before, in the order given.
    """
    targets = [tx.get(task_id) for task_id in ids]
    changed: list[str] = []
    for task in targets:
        if not task.focus or task.id in changed:
            continue
        tx.replace(task.updated({"focus": False, "updated_at": now()}), "unfocus")
        changed.append(task.id)
    return changed


def focused_ids(tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids of every focused milestone, in id order.

    Args:
        tasks: Every task by id.

    Returns:
        The focused ids, sorted.
    """
    return sorted((task.id for task in tasks.values() if task.focus), key=id_sort_key)
