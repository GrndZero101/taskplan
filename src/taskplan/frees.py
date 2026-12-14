"""How much work closing a task frees: the ranking of `tp mine`.

`frees_counts` builds, once, the edges "waits on this" (`_waiters`): each open task's dependents,
and for a task in a milestone, that milestone. It then walks them from every open task
(`_reach`), iteratively, counting each open task reached once. So a checkpoint that gates a task
of a milestone frees the task, the milestone, and everything waiting on the milestone. Only this
store's tasks count; a task in another project waiting through `waits_on` is not followed.

`behind_owner` walks the same edges from every one of the owner's open items at once
(`owner_items`, through `_reached`), so a task waiting on several of them counts once: the work the
owner holds back, for the Projects tab's summary strip (docs/spec-progress.md).
"""

from collections.abc import Mapping

from .models import CLOSED, Kind, Owner, Task, id_sort_key
from .parked import is_parked


def _waiters(tasks: Mapping[str, Task]) -> dict[str, list[str]]:
    """Return the open tasks that wait directly on each task id; a parked task waits on nothing."""
    waiters: dict[str, list[str]] = {}
    for task in tasks.values():
        if task.status in CLOSED or is_parked(task):
            continue
        for dep_id in task.depends_on:
            waiters.setdefault(dep_id, []).append(task.id)
        parent = tasks.get(task.parent) if task.parent else None
        if parent is not None and parent.status not in CLOSED:
            waiters.setdefault(task.id, []).append(parent.id)
    return waiters


def _reached(starts: list[str], waiters: Mapping[str, list[str]]) -> set[str]:
    """Return the distinct tasks that wait on any of `starts`, directly or through others."""
    seen: set[str] = set()
    pending: list[str] = []
    for start in starts:
        pending.extend(waiters.get(start, []))
    while pending:
        task_id = pending.pop()
        if task_id in seen:
            continue
        seen.add(task_id)
        pending.extend(waiters.get(task_id, []))
    return seen


def _reach(start: str, waiters: Mapping[str, list[str]]) -> int:
    """Return how many distinct tasks wait on `start`, directly or through others."""
    reached = _reached([start], waiters)
    reached.discard(start)
    return len(reached)


def owner_items(tasks: Mapping[str, Task]) -> list[str]:
    """Return the owner's open items: checkpoints and human-owned tasks, parked ones aside.

    Args:
        tasks: Every task, by id.

    Returns:
        Their ids, in id order.
    """
    items: list[str] = []
    for task in tasks.values():
        if task.status in CLOSED or is_parked(task):
            continue
        if task.kind is Kind.checkpoint or task.owner is Owner.human:
            items.append(task.id)
    return sorted(items, key=id_sort_key)


def behind_owner(tasks: Mapping[str, Task]) -> int:
    """Return how much open work waits on the owner's open items, directly or through others.

    The walk follows the edges `frees_counts` does, so it passes through a milestone to what
    waits on it; milestones and the owner's own items are not counted, and each task once.

    Args:
        tasks: Every task, by id.

    Returns:
        The count of open work tasks held back by the owner.
    """
    items = owner_items(tasks)
    reached = _reached(items, _waiters(tasks))
    held = reached.difference(items)
    return sum(1 for task_id in held if tasks[task_id].kind is not Kind.milestone)


def frees_counts(tasks: Mapping[str, Task]) -> dict[str, int]:
    """Return, for each open task, how many open tasks cannot become ready until it closes.

    Args:
        tasks: Every task, by id.

    Returns:
        The count of freed tasks, by the id of each open task.
    """
    waiters = _waiters(tasks)
    counts: dict[str, int] = {}
    for task in tasks.values():
        if task.status not in CLOSED:
            counts[task.id] = _reach(task.id, waiters)
    return counts
