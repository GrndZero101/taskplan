"""The refusals of `tp task done`, `tp task approve` and `tp task unblock` that need no running, in one place.

The flow: the CLI (`actions.done`, `actions.approve`, `lifecycle.unblock`) and the TUI
(`tui.selection`) each call `done_refusal`, `approve_refusal` or `unblock_refusal` with the
task, every task of its project and the waits `waits.unsatisfied` found. `_closing_refusal` runs
the checks in the CLI's order: the start that `--force-start` does first, the status move, open
dependencies, open children, then waits on other projects. The first failure comes back as a
`TpError`, or None when the CLI would go on. `raise_refusal` raises what these return.

Not covered, and so accepted surprises: a failing verify command, the sign-offs a checkpoint
needs, and the terminal check of `tp task approve`. They need a run, a store or a terminal.
"""

from collections.abc import Mapping

from .decisions import delegated_refusal
from .errors import ErrorCode, TpError
from .models import Status, Task
from .parked import is_parked
from .refusal import children_refusal, deps_refusal
from .transitions import (
    allowed_targets,
    check_transition,
    open_children,
    open_dependencies,
    parked_refusal,
)
from .waits import WaitReader, WaitState, held_entries, unsatisfied_refusal

type Unmet = Mapping[str, list[WaitState]]


def raise_refusal(found: TpError | None) -> None:
    """Raise `found` when it is an error.

    Args:
        found: What a `*_refusal` function returned.

    Raises:
        TpError: `found`, when it is not None.
    """  # noqa: DOC502 - ruff cannot see that the variable it raises is a TpError
    if found is not None:
        raise found


def _transition_refusal(task: Task, target: Status, *, via_approve: bool = False) -> TpError | None:
    """Return the `E_TRANSITION` error for moving `task` to `target`, or None when allowed."""
    try:
        check_transition(task, target, via_approve=via_approve)
    except TpError as e:
        return e
    return None


def _dependency_refusal(
    task: Task, tasks: Mapping[str, Task], unmet: Unmet, reader: WaitReader | None
) -> TpError | None:
    """Return the refusal over open dependencies, open children and waits, or None."""
    pending = open_dependencies(task, tasks)
    if pending:
        return deps_refusal(
            task,
            pending,
            tasks,
            "finish the dependencies first",
            reader=reader,
            held=None if reader else held_entries(unmet),
        )
    children = open_children(task, tasks)
    if children:
        return children_refusal(task, children)
    waiting = unmet.get(task.id)
    if waiting:
        return unsatisfied_refusal(task, waiting)
    return None


def _closing_refusal(
    task: Task,
    tasks: Mapping[str, Task],
    unmet: Unmet,
    reader: WaitReader | None,
    *,
    via_approve: bool,
) -> TpError | None:
    """Return why `task` cannot be closed, as `gate` checks it before running anything."""
    closing = task
    if not via_approve and task.status is Status.todo and Status.done not in allowed_targets(task):
        started = _transition_refusal(task, Status.doing)
        if started is not None:
            return started
        closing = task.updated({"status": Status.doing})
    moved = _transition_refusal(closing, Status.done, via_approve=via_approve)
    if moved is not None:
        return moved
    undecided = delegated_refusal(task)
    if undecided is not None:
        return undecided
    return _dependency_refusal(task, tasks, unmet, reader)


def done_refusal(
    task: Task, tasks: Mapping[str, Task], unmet: Unmet, reader: WaitReader | None = None
) -> TpError | None:
    """Return why `tp task done --force-start` would refuse `task` before running anything.

    Args:
        task: The task to finish.
        tasks: Every task of its project, by id.
        unmet: The waits on other projects that are not done, by task id.
        reader: Resolves the waits of the dependencies' chain for the refusal's frontier, only
            when given; otherwise `unmet` is all that is known of other projects.

    Returns:
        The refusal error, or None when the CLI would go on to the verify command.
    """
    return _closing_refusal(task, tasks, unmet, reader, via_approve=False)


def approve_refusal(
    task: Task, tasks: Mapping[str, Task], unmet: Unmet, reader: WaitReader | None = None
) -> TpError | None:
    """Return why `tp task approve` would refuse `task` before running anything.

    Args:
        task: The checkpoint to approve.
        tasks: Every task of its project, by id.
        unmet: The waits on other projects that are not done, by task id.
        reader: Resolves the waits of the dependencies' chain for the refusal's frontier, only
            when given; otherwise `unmet` is all that is known of other projects.

    Returns:
        The refusal error, or None when the CLI would go on to the verify command.
    """
    return _closing_refusal(task, tasks, unmet, reader, via_approve=True)


def unblock_refusal(task: Task) -> TpError | None:
    """Return why `tp task unblock` would refuse `task`, or None when it is blocked.

    Args:
        task: The task to unblock.

    Returns:
        The `E_TRANSITION` error, or None when the task is blocked.
    """
    if task.status is Status.blocked:
        return None
    if is_parked(task):
        return parked_refusal(task, Status.todo)
    return TpError(
        ErrorCode.E_TRANSITION,
        f"{task.id} is {task.status}, not blocked",
        details={"id": task.id, "from": str(task.status), "to": str(Status.todo)},
        hint="only a blocked task can be unblocked",
    )
