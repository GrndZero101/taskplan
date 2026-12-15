"""Read-only questions about the store: the next ready task, filtered lists, the status summary.

Every function takes a `{id: Task}` mapping and returns plain data; none touches the disk. Those
deciding readiness also take `held`: the ids of tasks waiting on another project, which the
caller resolves (`waits.unsatisfied`) and which are never ready.
"""

import dataclasses
import functools
from collections.abc import Collection, Mapping, Sequence

from .decision_feed import waiting_counts
from .focusing import focused_ids
from .models import Kind, Owner, Status, Task, id_sort_key
from .parked import is_parked
from .progress import Progress, project_progress
from .signoffs import SignoffRule, applies_to, pending_roles
from .taskstate import State, state_of
from .transitions import effective_owner, is_awaiting_approval, is_ready


def _in_focus(task: Task, focused: Collection[str]) -> bool:
    """Return True when `task` is a focused milestone or one of its children."""
    return task.id in focused or task.parent in focused


def _ready_sort_key(task: Task, focused: Collection[str]) -> tuple[int, bool, tuple[str, int]]:
    """Return the key that orders ready tasks by priority (0 first), then focus first, then id."""
    return (task.priority, not _in_focus(task, focused), id_sort_key(task.id))


def ready_tasks(
    tasks: Mapping[str, Task], parent: str | None = None, held: Collection[str] = frozenset()
) -> list[Task]:
    """Return every ready task, highest priority first, optionally only under one milestone.

    Within a priority, the work of a focused milestone comes first: focus is the owner's signal
    of what they want finished. It orders and never limits; priority still outranks it.

    Args:
        tasks: Every task, by id.
        parent: The id of a milestone to limit the tasks to, or None for all.
        held: The ids of the tasks waiting on another project.

    Returns:
        The ready tasks, by priority, then focused work first, then id.
    """
    ready = [
        task
        for task in tasks.values()
        if is_ready(task, tasks, held) and (parent is None or parent in {task.parent, task.id})
    ]
    focused = frozenset(focused_ids(tasks))
    return sorted(ready, key=functools.partial(_ready_sort_key, focused=focused))


def next_task(
    tasks: Mapping[str, Task], parent: str | None = None, held: Collection[str] = frozenset()
) -> Task | None:
    """Return the single highest-priority ready task, or None.

    Args:
        tasks: Every task, by id.
        parent: The id of a milestone to limit the tasks to, or None for all.
        held: The ids of the tasks waiting on another project.

    Returns:
        The first ready task, or None when nothing is ready.
    """
    ready = ready_tasks(tasks, parent, held)
    return ready[0] if ready else None


def awaiting_approval(tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids of open checkpoints whose dependencies are done, sorted by id.

    Args:
        tasks: Every task, by id.

    Returns:
        The ids of the checkpoints awaiting approval.
    """
    ordered = sorted(tasks.values(), key=_task_key)
    return [task.id for task in ordered if is_awaiting_approval(task, tasks)]


# What `tp task list` shows when no status is asked for: the open tasks, not the closed history.
OPEN_STATUSES = (Status.todo, Status.doing, Status.blocked)


def listed_statuses(given: Sequence[Status] | None, *, every: bool) -> tuple[Status, ...]:
    """Return the statuses `tp task list` keeps: those asked for, else every one, else the open ones.

    Args:
        given: The `--status` values, or None when the flag was not used.
        every: Whether `--all` was passed; an explicit `--status` still wins.

    Returns:
        The statuses to keep; empty means every status.
    """
    if given:
        return tuple(given)
    if every:
        return ()
    return OPEN_STATUSES


@dataclasses.dataclass(frozen=True)
class TaskFilter:
    """The filters of `tp task list`; an empty field matches everything."""

    statuses: Collection[Status] = ()
    kind: Kind | None = None
    parent: str | None = None
    tag: str | None = None
    ready: bool = False
    limit: int | None = None
    # Who does the task: a checkpoint is always the owner's (`transitions.effective_owner`).
    owner: Owner | None = None
    # Tasks waiting on another project, which `ready` must leave out.
    held: frozenset[str] = frozenset()
    # Only parked tasks.
    parked: bool = False


def _matches(task: Task, tasks: Mapping[str, Task], wanted: TaskFilter) -> bool:
    """Return True when `task` passes every filter in `wanted`."""
    checks = (
        not wanted.statuses or task.status in wanted.statuses,
        wanted.kind is None or task.kind is wanted.kind,
        wanted.parent is None or task.parent == wanted.parent,
        wanted.tag is None or wanted.tag in task.tags,
        not wanted.ready or is_ready(task, tasks, wanted.held),
        wanted.owner is None or effective_owner(task) is wanted.owner,
        not wanted.parked or is_parked(task),
    )
    return all(checks)


def filter_tasks(tasks: Mapping[str, Task], wanted: TaskFilter) -> list[Task]:
    """Return the tasks matching `wanted`, sorted by id, at most `limit` of them.

    Args:
        tasks: Every task, by id.
        wanted: The filters to apply.

    Returns:
        The matching tasks.
    """
    ordered = sorted(tasks.values(), key=_task_key)
    matched = [task for task in ordered if _matches(task, tasks, wanted)]
    return matched[: wanted.limit] if wanted.limit is not None else matched


def _task_key(task: Task) -> tuple[str, int]:
    """Return the key that sorts tasks by id."""
    return id_sort_key(task.id)


@dataclasses.dataclass(frozen=True)
class BlockedItem:
    """A blocked task and why."""

    id: str
    title: str
    reason: str


@dataclasses.dataclass(frozen=True)
class StatusSummary:
    """What `tp status` reports."""

    total: int
    counts: dict[str, int]
    doing: list[str]
    ready: int
    next: str | None
    blocked: list[BlockedItem]
    awaiting_approval: list[str] = dataclasses.field(default_factory=list)
    awaiting_signoff: list[str] = dataclasses.field(default_factory=list)
    needs_decision: list[str] = dataclasses.field(default_factory=list)
    open_questions: int = 0
    # Open tasks held by waits on other projects, each with its unsatisfied waits (0.4.0).
    waiting_on_projects: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    # Open tasks the owner must do that wait on nothing else (state `human`).
    human_owned: list[str] = dataclasses.field(default_factory=list)
    # Percent done over all the work and over focused milestones (`progress.py`).
    progress: Progress | None = None
    # Orphans holding the `require_parent = "all"` guard; while any remain there is no next task.
    unreconciled: list[str] = dataclasses.field(default_factory=list)
    # Decisions waiting on the owner, and how many of those block work (docs/spec-decisions.md).
    decisions_waiting: int = 0
    decisions_blocking: int = 0
    # Parked tasks, off the critical path; their stored status stays todo (docs/spec-parked.md).
    parked: list[str] = dataclasses.field(default_factory=list)


def needs_decision(tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids of blocked tasks waiting on a decision, sorted by id.

    Args:
        tasks: Every task, by id.

    Returns:
        The ids of the tasks that need a decision.
    """
    ordered = sorted(tasks.values(), key=_task_key)
    return [task.id for task in ordered if task.needs_decision]


def human_owned(tasks: Mapping[str, Task], held: Collection[str] = frozenset()) -> list[str]:
    """Return the ids of open tasks the owner must do and can do now, sorted by id.

    Args:
        tasks: Every task, by id.
        held: The ids of the tasks waiting on another project.

    Returns:
        The ids of the tasks in state `human`.
    """
    ordered = sorted(tasks.values(), key=_task_key)
    return [task.id for task in ordered if state_of(task, tasks, held) is State.human]


def count_open_questions(tasks: Mapping[str, Task]) -> int:
    """Return how many questions across the store have no answer.

    Args:
        tasks: Every task, by id.

    Returns:
        The number of unanswered questions.
    """
    total = 0
    for task in tasks.values():
        total += sum(1 for question in task.questions if question.answer is None)
    return total


def awaiting_signoff(tasks: Mapping[str, Task], rules: Sequence[SignoffRule]) -> list[str]:
    """Return doing tasks whose verify passed or never ran, but lack a required sign-off.

    Only a view: staleness needs git, so a sign-off that passed counts here even if stale.

    Args:
        tasks: Every task, by id.
        rules: The sign-off rules that say which tags need which roles.

    Returns:
        The ids of the tasks still missing a sign-off.
    """
    found: list[str] = []
    for task in sorted(tasks.values(), key=_task_key):
        if task.status is not Status.doing or not applies_to(task):
            continue
        if task.last_verify is not None and not task.last_verify.passed:
            continue
        if pending_roles(task, rules):
            found.append(task.id)
    return found


def summarize(
    tasks: Mapping[str, Task],
    signoff_rules: Sequence[SignoffRule] = (),
    waiting: Mapping[str, list[str]] | None = None,
    unreconciled: Sequence[str] = (),
) -> StatusSummary:
    """Return counts, doing, ready, next, blockers, checkpoints awaiting approval, sign-offs.

    `waiting` maps each task held by waits on other projects to those waits, described.
    `unreconciled` names the orphans holding the reconcile guard; while any remain, `next` is None,
    as `tp task next` refuses.

    Args:
        tasks: Every task, by id.
        signoff_rules: The sign-off rules; none skips the sign-off list.
        waiting: The held tasks and their waits, or None when there are none.
        unreconciled: The orphans holding the reconcile guard, from `parents.unreconciled`.

    Returns:
        The summary `tp status` reports.
    """
    counts = {str(status): 0 for status in Status}
    for task in tasks.values():
        counts[str(task.status)] += 1
    ordered = sorted(tasks.values(), key=_task_key)
    doing = [task.id for task in ordered if task.status is Status.doing]
    blocked = [
        BlockedItem(task.id, task.title, task.blocked_reason or "")
        for task in ordered
        if task.status is Status.blocked
    ]
    held = frozenset(waiting or {})
    ready = ready_tasks(tasks, held=held)
    first = ready[0].id if ready and not unreconciled else None
    decisions = waiting_counts(ordered)
    return StatusSummary(
        total=len(tasks),
        counts=counts,
        doing=doing,
        ready=len(ready),
        next=first,
        blocked=blocked,
        awaiting_approval=awaiting_approval(tasks),
        awaiting_signoff=awaiting_signoff(tasks, signoff_rules) if signoff_rules else [],
        needs_decision=needs_decision(tasks),
        progress=project_progress(tasks),
        open_questions=count_open_questions(tasks),
        waiting_on_projects=dict(waiting or {}),
        human_owned=human_owned(tasks, held),
        unreconciled=list(unreconciled),
        parked=[task.id for task in ordered if is_parked(task)],
        decisions_waiting=decisions.waiting,
        decisions_blocking=decisions.blocking,
    )
