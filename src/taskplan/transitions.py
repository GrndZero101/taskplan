"""Which status changes are allowed, and when a task is ready to work on.

`check_transition` is the single place the status rules live; every command that changes a
status goes through it. `is_ready` and `open_children` are the graph-free readiness rules the
`next` command and the verify gate share.

A checkpoint is the owner's to close. It is never ready and never started, so `tp task next` never
hands it out; it moves from todo to done only through `tp task approve` (`via_approve=True`). Once its
own dependencies are done it is *awaiting approval* (`is_awaiting_approval`).
"""

from collections.abc import Collection, Mapping

from .errors import ErrorCode, TpError
from .models import CLOSED, Kind, Owner, Status, Task
from .parked import is_parked, is_parked_milestone

ALLOWED: dict[Status, frozenset[Status]] = {
    Status.todo: frozenset({Status.doing, Status.blocked, Status.cancelled}),
    Status.doing: frozenset({Status.done, Status.blocked, Status.todo}),
    Status.blocked: frozenset({Status.todo, Status.doing, Status.cancelled}),
    Status.done: frozenset({Status.todo}),
    Status.cancelled: frozenset(),
}
# A milestone is never worked on itself; it closes once its children have, so `tp task done` may close
# it straight from todo, with no start (and no store write) before its verify command runs. A
# checkpoint likewise closes from todo, but only through `tp task approve`.
TODO_TO_DONE: dict[Status, frozenset[Status]] = {Status.todo: frozenset({Status.done})}
APPROVE_HINT = (
    "a checkpoint closes only through `tp task approve`, which a person runs in a terminal"
)


def allowed_targets(task: Task) -> frozenset[Status]:
    """Return the statuses `task` may move to from its current one.

    Args:
        task: The task to move.

    Returns:
        The allowed target statuses.
    """
    targets = ALLOWED[task.status]
    if task.kind in {Kind.milestone, Kind.checkpoint}:
        targets |= TODO_TO_DONE.get(task.status, frozenset())
    if task.kind is Kind.checkpoint:
        targets -= {Status.doing}
    return targets


def _check_checkpoint(task: Task, target: Status, *, via_approve: bool) -> None:
    """Raise `E_TRANSITION` for a checkpoint started, or closed other than by `tp task approve`.

    Raises:
        TpError: `E_TRANSITION` when a todo checkpoint is started or closed another way.
    """
    if task.kind is not Kind.checkpoint or task.status is not Status.todo:
        return
    if target is Status.doing or (target is Status.done and not via_approve):
        raise TpError(
            ErrorCode.E_TRANSITION,
            f"{task.id} is a checkpoint; it cannot move from {task.status} to {target}",
            details={"id": task.id, "from": str(task.status), "to": str(target)},
            hint=APPROVE_HINT,
        )


def parked_refusal(task: Task, target: Status) -> TpError:
    """Return the `E_TRANSITION` error for moving a parked task to `target`.

    Args:
        task: The parked task.
        target: The status it was asked to move to.

    Returns:
        The error, whose hint unparks the task.
    """
    return TpError(
        ErrorCode.E_TRANSITION,
        f"{task.id} is parked; it cannot move to {target}",
        details={"id": task.id, "from": "parked", "to": str(target)},
        hint=f"bring it back first with `tp plan unpark {task.id}`",
    )


def _check_parked(task: Task, target: Status) -> None:
    """Raise `E_TRANSITION` for a parked task, or the Parked milestone, moved anywhere but cancelled.

    The Parked milestone is never started, blocked or closed: it holds parked work for as long as
    there is any. Cancelling it while it still holds some is refused by the caller, which sees the
    store (`parked.refuse_cancelling_parked`).

    Raises:
        TpError: `E_TRANSITION` when `task` is parked or the Parked milestone and `target` is not
            cancelled.
    """  # noqa: DOC501 - ruff reads `raise parked_refusal(...)` as a class; it raises TpError
    if target is Status.cancelled:
        return
    if is_parked(task):
        raise parked_refusal(task, target)
    if is_parked_milestone(task):
        raise TpError(
            ErrorCode.E_TRANSITION,
            f"{task.id} is the Parked milestone; it never moves to {target}",
            details={"id": task.id, "from": str(task.status), "to": str(target)},
            hint="it holds parked work and is never started or closed; `tp plan unpark` its tasks",
        )


def check_transition(
    task: Task, target: Status, *, via_reopen: bool = False, via_approve: bool = False
) -> None:
    """Raise `E_TRANSITION` unless `task` may move from its status to `target`.

    `done` -> `todo` is allowed only through `tp task reopen`, which passes `via_reopen=True`; a
    checkpoint reaches `done` only through `tp task approve`, which passes `via_approve=True`. A parked
    task may only be cancelled; anything else waits for `tp plan unpark`.

    Args:
        task: The task to move.
        target: The status to move it to.
        via_reopen: Whether the move is `tp task reopen`.
        via_approve: Whether the move is `tp task approve`.

    Raises:
        TpError: `E_TRANSITION` when the move is not allowed.
    """
    _check_checkpoint(task, target, via_approve=via_approve)
    _check_parked(task, target)
    current = task.status
    allowed = target in allowed_targets(task)
    if current is Status.done and not via_reopen:
        allowed = False
    if via_approve and task.kind is not Kind.checkpoint:
        allowed = False
    if allowed:
        return
    hint = _transition_hint(task, target, via_approve=via_approve)
    raise TpError(
        ErrorCode.E_TRANSITION,
        f"cannot move {task.id} from {current} to {target}",
        details={"id": task.id, "from": str(current), "to": str(target)},
        hint=hint,
    )


TODO_DONE_HINT = (
    "start the task first with `tp task start ID`, or pass --force-start to `tp task done`"
)
BLOCKED_DONE_HINT = (
    "a blocked task is stuck for a reason: fix it, then `tp task start ID` and `tp task done ID`"
)


def _transition_hint(task: Task, target: Status, *, via_approve: bool) -> str:
    """Return the command that would make the requested change possible."""
    current = task.status
    if via_approve and task.kind is not Kind.checkpoint:
        return "`tp task approve` closes only checkpoints; close this task with `tp task done`"
    if current is Status.done:
        return "a done task changes only through `tp task reopen ID --reason TEXT`"
    if current is Status.cancelled:
        return "a cancelled task is final; add a new task instead"
    if task.kind is Kind.checkpoint:
        blocked = current is Status.blocked and target is Status.done
        return "unblock it first with `tp task unblock ID`" if blocked else APPROVE_HINT
    if target is Status.done:
        return BLOCKED_DONE_HINT if current is Status.blocked else TODO_DONE_HINT
    allowed = ", ".join(sorted(str(status) for status in ALLOWED[current])) or "nothing"
    return f"from {current} a task can move to: {allowed}"


def open_dependencies(task: Task, tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids `task` depends on that are not yet done, in dependency order.

    Args:
        task: The task whose dependencies are checked.
        tasks: Every task, by id.

    Returns:
        The ids of the dependencies that are missing or not done.
    """
    pending: list[str] = []
    for dep_id in task.depends_on:
        dep = tasks.get(dep_id)
        if dep is None or dep.status is not Status.done:
            pending.append(dep_id)
    return pending


def children_of(milestone_id: str, tasks: Mapping[str, Task]) -> list[Task]:
    """Return the tasks whose parent is `milestone_id`.

    Args:
        milestone_id: The id of the milestone.
        tasks: Every task, by id.

    Returns:
        The milestone's children, whatever their status.
    """
    return [task for task in tasks.values() if task.parent == milestone_id]


def open_children(task: Task, tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids of a milestone's children that are neither done nor cancelled.

    Args:
        task: The task to check; any kind but a milestone has no children.
        tasks: Every task, by id.

    Returns:
        The ids of the open children, empty for a task that is not a milestone.
    """
    if task.kind is not Kind.milestone:
        return []
    return [child.id for child in children_of(task.id, tasks) if child.status not in CLOSED]


def effective_owner(task: Task) -> Owner:
    """Return who has to do `task`: the owner for a checkpoint, else its stored owner or agent.

    Args:
        task: The task to look at.

    Returns:
        `Owner.human` for a checkpoint, else the task's owner, defaulting to `Owner.agent`.
    """
    if task.kind is Kind.checkpoint:
        return Owner.human
    return task.owner or Owner.agent


def is_ready(task: Task, tasks: Mapping[str, Task], held: Collection[str] = frozenset()) -> bool:
    """Return True when `task` is todo, its dependencies are done, and it has no open children.

    A checkpoint is never ready: only a person closes it. Nor is a task the owner must do, nor a
    parked one or the Parked milestone that holds them, which is never closed, nor one in `held`,
    the tasks waiting on another project (`waits.unsatisfied`).

    Args:
        task: The task to check.
        tasks: Every task, by id.
        held: The ids of the tasks waiting on another project.

    Returns:
        True when an agent may start `task` now.
    """
    if task.status is not Status.todo or task.id in held:
        return False
    if is_parked(task) or is_parked_milestone(task):
        return False
    if effective_owner(task) is Owner.human:
        return False
    if open_dependencies(task, tasks):
        return False
    return not open_children(task, tasks)


def is_awaiting_approval(task: Task, tasks: Mapping[str, Task]) -> bool:
    """Return True for an open checkpoint whose own dependencies are done.

    Args:
        task: The task to check.
        tasks: Every task, by id.

    Returns:
        True when `task` is a todo checkpoint with no open dependency.
    """
    if task.kind is not Kind.checkpoint or task.status is not Status.todo:
        return False
    return not open_dependencies(task, tasks)
