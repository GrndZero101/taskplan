"""The tree of `tp tree`: milestones, their health, and one row per task, as dataclasses.

`build_tree` is the one entry point. It orders the milestones (focused first, then by id, the
Parked milestone last) and, for each (`_milestone`), splits its parented tasks into children and gates (parented checkpoints),
appends the checkpoints that depend on it as gates counted nowhere (`_depending_gates`), counts
progress over the parented tasks (`_progress`) and health over their states (`health_of`), and
adds the scope of a focused one (`scope.scope_of`). The project's own figures come from
`progress.project_progress`, over every task whatever the options show. Every row (`_row`) carries the task's one state
from `taskstate.state_of`, so the tree agrees with `tp task next`, `tp status` and `tp mine`. Tasks with
no milestone form `unparented`, gates of a milestone included.

Nothing here renders or touches the disk: `render/tree.py` draws a `Tree`, and its JSON is the
dataclasses serialised (`tree_data`). Closed rows are left out unless `with_done`; their counts
stay in `progress`.
"""

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pydantic_core import to_jsonable_python

from .models import Event, Kind, Status, Task, id_sort_key
from .parked import is_parked, is_parked_milestone
from .progress import Progress as ProjectProgress
from .progress import project_progress
from .replacing import fix_text
from .scope import Scope, scope_of
from .taskstate import State, cancelled_dependency, state_of
from .transitions import effective_owner, open_dependencies


@dataclasses.dataclass(frozen=True)
class TreeOptions:
    """What `tp tree` was asked to show: one milestone, only focused ones, closed rows too."""

    only: str | None = None
    focus_only: bool = False
    with_done: bool = False


@dataclasses.dataclass(frozen=True)
class TreeRow:
    """One task under a milestone: who holds it, its state, and what it waits on."""

    id: str
    kind: str
    title: str
    status: str
    priority: int
    owner: str
    state: State
    waits_on: list[str]
    blocked_reason: str | None
    fix: str | None
    # The cancelled dependency that makes a `stuck` task stuck.
    cancelled_dependency: str | None = None


@dataclasses.dataclass(frozen=True)
class Progress:
    """Parented tasks done, out of those neither cancelled nor parked; and how many were each."""

    done: int
    total: int
    cancelled: int
    parked: int = 0


@dataclasses.dataclass(frozen=True)
class Health:
    """Open tasks by bucket; the buckets never overlap and sum to the open tasks."""

    ready: int
    doing: int
    waiting: int
    human: int
    blocked: int


@dataclasses.dataclass(frozen=True)
class MilestoneNode:
    """A milestone with its health, its rows, and the checkpoints that gate it."""

    id: str
    title: str
    status: str
    focus: bool
    progress: Progress
    health: Health
    scope: Scope | None
    children: list[TreeRow]
    gates: list[TreeRow]


@dataclasses.dataclass(frozen=True)
class Tree:
    """Every milestone shown, in order, and the tasks in none."""

    milestones: list[MilestoneNode]
    unparented: list[TreeRow]
    unparented_progress: Progress
    # The whole project's figures, whatever the options narrow the milestones to.
    progress: ProjectProgress


_BUCKETS: dict[State, str] = {
    State.ready: "ready",
    State.doing: "doing",
    State.waiting: "waiting",
    State.held: "waiting",
    State.human: "human",
    State.awaiting_approval: "human",
    State.needs_decision: "human",
    State.blocked: "blocked",
    State.stuck: "blocked",
}


def health_of(rows: Iterable[TreeRow]) -> Health:
    """Return the health buckets of the open rows.

    Args:
        rows: The rows to count.

    Returns:
        How many rows are ready, doing, waiting, human or blocked.
    """
    counts = {"ready": 0, "doing": 0, "waiting": 0, "human": 0, "blocked": 0}
    for row in rows:
        bucket = _BUCKETS.get(row.state)
        if bucket is not None:
            counts[bucket] += 1
    return Health(**counts)


def _waits(
    task: Task, state: State, tasks: Mapping[str, Task], held: Mapping[str, list[str]]
) -> list[str]:
    """Return what a waiting or held task waits on: open dependency ids, or qualified ids."""
    if state is State.waiting:
        return open_dependencies(task, tasks)
    if state is State.held:
        return list(held.get(task.id, []))
    return []


def _row(task: Task, tasks: Mapping[str, Task], held: Mapping[str, list[str]]) -> TreeRow:
    """Return the row of one task."""
    state = state_of(task, tasks, held)
    cancelled = cancelled_dependency(task, tasks) if state is State.stuck else None
    return TreeRow(
        id=task.id,
        kind=str(task.kind),
        title=task.title,
        status=str(task.status),
        priority=task.priority,
        owner=str(effective_owner(task)),
        state=state,
        waits_on=_waits(task, state, tasks, held),
        blocked_reason=task.blocked_reason,
        fix=fix_text(task.id, cancelled) if cancelled is not None else None,
        cancelled_dependency=cancelled.id if cancelled is not None else None,
    )


def _by_priority(task: Task) -> tuple[int, tuple[str, int]]:
    """Return the sort key that orders tasks by priority, then id."""
    return (task.priority, id_sort_key(task.id))


def _by_id(task: Task) -> tuple[str, int]:
    """Return the sort key that orders tasks by id."""
    return id_sort_key(task.id)


def _progress(tasks: Iterable[Task]) -> Progress:
    """Return done out of neither cancelled nor parked, and the cancelled and parked counts."""
    listed = list(tasks)
    parked = sum(1 for task in listed if is_parked(task))
    statuses = [task.status for task in listed if not is_parked(task)]
    cancelled = statuses.count(Status.cancelled)
    return Progress(statuses.count(Status.done), len(statuses) - cancelled, cancelled, parked)


def _shown(rows: list[TreeRow], *, with_done: bool) -> list[TreeRow]:
    """Return the rows to list: every one with `with_done`, else the open ones."""
    if with_done:
        return rows
    return [row for row in rows if row.state not in {State.done, State.cancelled}]


def _depending_gates(milestone_id: str, tasks: Mapping[str, Task]) -> list[Task]:
    """Return the checkpoints outside the milestone that depend on it, in id order."""
    found = [
        task
        for task in tasks.values()
        if task.kind is Kind.checkpoint
        and milestone_id in task.depends_on
        and task.parent != milestone_id
    ]
    return sorted(found, key=_by_id)


@dataclasses.dataclass(frozen=True)
class _Context:
    """What every milestone node is built from."""

    tasks: Mapping[str, Task]
    events: Sequence[Event]
    held: Mapping[str, list[str]]
    with_done: bool


def _milestone(milestone: Task, context: _Context) -> MilestoneNode:
    """Return one milestone's node."""
    tasks = context.tasks
    parented = sorted((t for t in tasks.values() if t.parent == milestone.id), key=_by_priority)
    rows = [_row(task, tasks, context.held) for task in parented]
    children = [row for row in rows if row.kind != Kind.checkpoint]
    gates = [row for row in rows if row.kind == Kind.checkpoint]
    gates.extend(_row(gate, tasks, context.held) for gate in _depending_gates(milestone.id, tasks))
    scope = scope_of(milestone.id, tasks, context.events) if milestone.focus else None
    return MilestoneNode(
        id=milestone.id,
        title=milestone.title,
        status=str(milestone.status),
        focus=milestone.focus,
        progress=_progress(parented),
        health=health_of(rows),
        scope=scope,
        children=_shown(children, with_done=context.with_done),
        gates=_shown(gates, with_done=context.with_done),
    )


def _milestone_order(milestone: Task) -> tuple[bool, bool, tuple[str, int]]:
    """Return the sort key that orders milestones focused first, then by id, the Parked one last."""
    return (is_parked_milestone(milestone), not milestone.focus, id_sort_key(milestone.id))


def _wanted(milestones: list[Task], options: TreeOptions) -> list[Task]:
    """Return the milestones `options` asks for."""
    if options.only is not None:
        return [task for task in milestones if task.id == options.only]
    if options.focus_only:
        return [task for task in milestones if task.focus]
    return milestones


def _unparented(context: _Context) -> list[Task]:
    """Return the tasks in no milestone, other than milestones.

    A checkpoint that depends on a milestone is listed here too, as well as under it, so it shows
    even while that milestone is folded.
    """
    tasks = context.tasks.values()
    loose = [t for t in tasks if t.parent is None and t.kind is not Kind.milestone]
    return sorted(loose, key=_by_priority)


def build_tree(
    tasks: Mapping[str, Task],
    events: Sequence[Event],
    held: Mapping[str, list[str]],
    options: TreeOptions,
) -> Tree:
    """Return the tree of `tasks`; `held` maps each task waiting on another project to its waits.

    Args:
        tasks: Every task, by id.
        events: The event log, for a focused milestone's scope.
        held: The qualified ids each held task waits on, by task id.
        options: Which milestones to show, and whether to include done work.

    Returns:
        The milestone nodes, the tasks in no milestone, and the project's progress.
    """
    context = _Context(tasks, events, held, options.with_done)
    every = sorted((t for t in tasks.values() if t.kind is Kind.milestone), key=_milestone_order)
    nodes = [_milestone(milestone, context) for milestone in _wanted(every, options)]
    project = project_progress(tasks)
    if options.only is not None or options.focus_only:
        return Tree(nodes, [], Progress(0, 0, 0), project)
    loose = _unparented(context)
    rows = _shown([_row(task, tasks, held) for task in loose], with_done=options.with_done)
    return Tree(nodes, rows, _progress(loose), project)


def tree_data(tree: Tree) -> dict[str, Any]:
    """Return the tree as its JSON object: `milestones`, `unparented` and the project's `progress`.

    Args:
        tree: The tree to convert.

    Returns:
        The JSON-ready dict, without the `unparented_progress` field.
    """
    data = to_jsonable_python(tree)
    del data["unparented_progress"]
    return data
