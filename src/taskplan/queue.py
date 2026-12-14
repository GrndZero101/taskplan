"""The owner's queue of `tp mine`: what waits on the owner, actionable first, freeing most first.

`build_queue` takes one store's tasks. Every open task that is the owner's (a checkpoint, or
`owner: human`) or waits on the owner's decision is an item (`_item`). An item whose state is one
of the owner's (`taskstate.YOURS`) is actionable now, with what to do (`ACTIONS`); any other is
coming up, with the frontier it waits on (`taskstate.frontier`) or the label of what holds it.
Both lists are sorted by how much each frees (`frees.frees_counts`), then priority, then id.
`merge_queues` joins the queues of several stores, built one by one, and sorts them again;
nothing follows a wait from one store into another.
"""

import dataclasses
import re
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic_core import to_jsonable_python

from .frees import frees_counts
from .models import CLOSED, Owner, Task, id_sort_key
from .replacing import fix_text
from .taskstate import YOURS, Frontier, State, cancelled_dependency, frontier, state_of
from .transitions import effective_owner

ACTIONS: dict[State, str] = {
    State.awaiting_approval: "approve",
    State.needs_decision: "answer",
    State.human: "do",
}
TIME_LINE = re.compile(r"^\*\*Time:\*\*\s*(?P<value>.+?)\s*$", re.MULTILINE)


@dataclasses.dataclass(frozen=True)
class QueueItem:
    """One task waiting on the owner, and what it frees."""

    id: str
    project: str | None
    title: str
    kind: str
    owner: str
    state: State
    action: str | None
    frees: int
    milestone: str | None
    time: str | None
    frontier: Frontier | None
    label: str | None
    priority: int


@dataclasses.dataclass(frozen=True)
class Queue:
    """The items the owner can act on now, and those coming up."""

    now: list[QueueItem]
    coming_up: list[QueueItem]


def time_of(description: str) -> str | None:
    """Return the value of a runbook's `**Time:**` line, or None when there is none.

    Args:
        description: The task's description text.

    Returns:
        The text after `**Time:**`, or None.
    """
    match = TIME_LINE.search(description)
    return match["value"] if match else None


def hold_label(
    task: Task, state: State, tasks: Mapping[str, Task], held: Mapping[str, list[str]]
) -> str | None:
    """Return what holds a task that is not merely waiting, as `tp mine` words it, or None.

    Args:
        task: The task.
        state: Its state.
        tasks: Every task of its store, by id.
        held: What each held task waits on in other projects, by task id.

    Returns:
        `blocked: REASON`, `stuck — FIX`, or `waits on ENTRIES`; None in any other state.
    """
    if state is State.blocked:
        return f"blocked: {task.blocked_reason or ''}".rstrip()
    if state is State.stuck:
        cancelled = cancelled_dependency(task, tasks)
        return f"stuck — {fix_text(task.id, cancelled)}" if cancelled else "stuck"
    if state is State.held:
        return f"waits on {', '.join(held.get(task.id, []))}"
    return None


def _is_owners(task: Task, state: State) -> bool:
    """Return True for an open task that waits on the owner: theirs, or their decision.

    A parked task waits on no one, so it is never the owner's to act on or coming up.
    """
    if task.status in CLOSED or state is State.parked:
        return False
    return effective_owner(task) is Owner.human or state in YOURS


@dataclasses.dataclass(frozen=True)
class _Store:
    """One store's tasks, as the queue reads them."""

    tasks: Mapping[str, Task]
    held: Mapping[str, list[str]]
    frees: Mapping[str, int]
    project: str | None


def _item(task: Task, state: State, store: _Store) -> QueueItem:
    """Return the queue item of one of the owner's tasks."""
    now = state in YOURS
    waits = None
    if not now and state is State.waiting:
        waits = frontier(task.depends_on, store.tasks, store.held)
    task_id = f"{store.project}:{task.id}" if store.project else task.id
    return QueueItem(
        id=task_id,
        project=store.project,
        title=task.title,
        kind=str(task.kind),
        owner=str(effective_owner(task)),
        state=state,
        action=ACTIONS.get(state) if now else None,
        frees=store.frees.get(task.id, 0),
        milestone=task.parent,
        time=time_of(task.description),
        frontier=waits,
        label=None if now else hold_label(task, state, store.tasks, store.held),
        priority=task.priority,
    )


def _order(item: QueueItem) -> tuple[int, int, str, tuple[str, int]]:
    """Return the sort key: frees (most first), then priority, then project and id."""
    bare = item.id.rpartition(":")[2]
    return (-item.frees, item.priority, item.project or "", id_sort_key(bare))


def build_queue(
    tasks: Mapping[str, Task], held: Mapping[str, list[str]], project: str | None = None
) -> Queue:
    """Return one store's queue; with `project`, every id is qualified with it.

    Args:
        tasks: Every task in the store, by id.
        held: For each task id, the cross-project waits holding it.
        project: The store's project name; None for an unnamed store.

    Returns:
        The owner's tasks to act on now, and those coming up, each sorted.
    """
    store = _Store(tasks, held, frees_counts(tasks), project)
    now: list[QueueItem] = []
    coming: list[QueueItem] = []
    for task in tasks.values():
        state = state_of(task, tasks, held)
        if not _is_owners(task, state):
            continue
        item = _item(task, state, store)
        (now if item.action else coming).append(item)
    return Queue(sorted(now, key=_order), sorted(coming, key=_order))


def merge_queues(queues: Iterable[Queue]) -> Queue:
    """Return one queue holding every item of `queues`, sorted again.

    Args:
        queues: The per-store queues to combine.

    Returns:
        The merged queue.
    """
    now: list[QueueItem] = []
    coming: list[QueueItem] = []
    for queue in queues:
        now.extend(queue.now)
        coming.extend(queue.coming_up)
    return Queue(sorted(now, key=_order), sorted(coming, key=_order))


def queue_data(queue: Queue, projects: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the queue as `tp mine --json` reports it.

    Args:
        queue: The queue to report.
        projects: The per-project summaries to include under `projects`.

    Returns:
        The queue's JSON-ready data with `projects` added.
    """
    data = to_jsonable_python(queue)
    data["projects"] = projects
    return data
