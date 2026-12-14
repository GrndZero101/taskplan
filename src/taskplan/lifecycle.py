"""Status changes other than `done`, and notes: start, block, unblock, cancel, reopen, note.

Each function takes an open `Transaction`, checks the move with `check_transition`, and replaces
the task with an updated copy, which records the event. `done` lives in `gate.py`, because it
runs the verify command outside the lock.

`cancel` and `reopen` of a checkpoint are a person's to do, like `tp task approve`: the command passes
`at_terminal` (see `terminal.py`), and without it they refuse.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from .errors import ErrorCode, TpError
from .models import Kind, Note, Status, Task, utc_now
from .parked import refuse_cancelling_parked, refuse_parked_dependencies
from .preconditions import raise_refusal, unblock_refusal
from .questions import check_needs_decision, check_unblock
from .refusal import deps_refusal
from .store import Transaction
from .terminal import needs_terminal
from .transitions import check_transition, open_dependencies
from .waits import WaitReader


def _require_reason(reason: str | None, command: str) -> str:
    """Return `reason` stripped, or raise `E_USAGE` when it is empty.

    Raises:
        TpError: `E_USAGE` when `reason` is missing or blank.
    """
    text = (reason or "").strip()
    if text:
        return text
    raise TpError(
        ErrorCode.E_USAGE,
        f"`tp {command}` needs a reason",
        hint=f'pass --reason "why", e.g. tp {command} ID --reason "waiting on review"',
    )


def _with_note(task: Task, text: str, stamp: datetime) -> list[Note]:
    """Return the task's notes with one more appended."""
    return [*task.notes, Note(ts=stamp, text=text)]


def check_start(
    task: Task,
    tasks: Mapping[str, Task],
    *,
    force: bool = False,
    reader: WaitReader | None = None,
) -> None:
    """Raise unless `task` may move to doing; its dependencies must be done unless `force`.

    `reader` resolves waits on other projects for the refusal's frontier.

    Args:
        task: The task to start.
        tasks: Every task by id, to find its dependencies.
        force: Start even with open dependencies.
        reader: Resolves waits on other projects.

    Raises:
        TpError: `E_TRANSITION` when the task cannot move to doing, or `E_DEPS_NOT_DONE` when
            a dependency is open and `force` is not set.
    """  # noqa: DOC501, DOC502 - ruff reads `raise deps_refusal(...)` as a class; it raises TpError
    check_transition(task, Status.doing)
    pending = open_dependencies(task, tasks)
    if not pending or force:
        return
    raise deps_refusal(
        task,
        pending,
        tasks,
        "finish those first (`tp task next` picks a ready task), or pass --force",
        reader=reader,
    )


def start(
    tx: Transaction,
    task_id: str,
    *,
    force: bool = False,
    now: Callable[[], datetime] = utc_now,
    reader: WaitReader | None = None,
) -> Task:
    """Move a todo or blocked task to doing; its dependencies must be done unless `force`.

    Args:
        tx: The open transaction.
        task_id: The task to start.
        force: Start even with open dependencies.
        now: The clock, replaced in tests.
        reader: Resolves waits on other projects.

    Returns:
        The task after it moved to doing.
    """
    task = tx.get(task_id)
    check_start(task, tx.tasks, force=force, reader=reader)
    stamp = now()
    changes = {"status": Status.doing, "blocked_reason": None, "updated_at": stamp}
    if task.started_at is None:
        changes["started_at"] = stamp
    updated = task.updated(changes)
    tx.replace(updated, "start")
    return updated


def block(
    tx: Transaction,
    task_id: str,
    reason: str | None,
    now: Callable[[], datetime] = utc_now,
    *,
    needs_decision: bool = False,
) -> Task:
    """Move a task to blocked, recording why; `needs_decision` needs an open question.

    Args:
        tx: The open transaction.
        task_id: The task to block.
        reason: Why it is blocked; required.
        now: The clock, replaced in tests.
        needs_decision: Mark the task as waiting on the owner's answer.

    Returns:
        The task after it moved to blocked.
    """
    text = _require_reason(reason, "block")
    task = tx.get(task_id)
    check_transition(task, Status.blocked)
    if needs_decision:
        check_needs_decision(task)
    stamp = now()
    changes: dict[str, object] = {
        "status": Status.blocked,
        "blocked_reason": text,
        "notes": _with_note(task, f"blocked: {text}", stamp),
        "updated_at": stamp,
    }
    if needs_decision:
        changes["needs_decision"] = True
    updated = task.updated(changes)
    tx.replace(updated, "block")
    return updated


def unblock(
    tx: Transaction,
    task_id: str,
    now: Callable[[], datetime] = utc_now,
    *,
    reset_rounds: bool = False,
) -> Task:
    """Move a blocked task back to todo, keeping its fix-round count unless `reset_rounds`.

    Args:
        tx: The open transaction.
        task_id: The task to unblock.
        now: The clock, replaced in tests.
        reset_rounds: Set the fix-round count back to zero.

    Returns:
        The task after it moved to todo.

    Raises:
        TpError: `E_TRANSITION` when the task is not blocked.
    """  # noqa: DOC502 - the error is raised by `raise_refusal`, which this calls
    task = tx.get(task_id)
    raise_refusal(unblock_refusal(task))
    check_unblock(task)
    changes: dict[str, object] = {
        "status": Status.todo,
        "blocked_reason": None,
        "needs_decision": False,
        "updated_at": now(),
    }
    if reset_rounds:
        changes["rounds"] = 0
    updated = task.updated(changes)
    tx.replace(updated, "unblock")
    return updated


def _check_person(task: Task, command: str, *, at_terminal: bool) -> None:
    """Raise when a checkpoint is changed by `tp <command>` without a person at a terminal.

    Raises:
        TpError: `E_USAGE` when a checkpoint is changed with no terminal.
    """  # noqa: DOC501, DOC502 - ruff reads `raise needs_terminal(...)` as a class; it raises TpError
    if task.kind is Kind.checkpoint and not at_terminal:
        action = f"`tp {command}` of checkpoint"
        raise needs_terminal(action, task.id)


def _cancel_changes(
    task: Task, reason: str | None, stamp: datetime, tasks: Mapping[str, Task], *, at_terminal: bool
) -> dict:
    """Return the changes cancelling `task`, after checking it may be cancelled."""
    text = _require_reason(reason, "cancel")
    _check_person(task, "cancel", at_terminal=at_terminal)
    check_transition(task, Status.cancelled)
    refuse_cancelling_parked(task, tasks)
    return {
        "status": Status.cancelled,
        "blocked_reason": None,
        "needs_decision": False,
        "focus": False,
        "parked": None,
        "notes": _with_note(task, f"cancelled: {text}", stamp),
        "updated_at": stamp,
    }


def cancel(
    tx: Transaction,
    task_id: str,
    reason: str | None,
    now: Callable[[], datetime] = utc_now,
    *,
    at_terminal: bool = True,
) -> Task:
    """Move a task to cancelled, recording why as a note. A checkpoint needs `at_terminal`.

    Args:
        tx: The open transaction.
        task_id: The task to cancel.
        reason: Why it is cancelled; required.
        now: The clock, replaced in tests.
        at_terminal: Whether a person is at a terminal; a checkpoint refuses without one.

    Returns:
        The task after it moved to cancelled.
    """
    task = tx.get(task_id)
    changes = _cancel_changes(task, reason, now(), tx.tasks, at_terminal=at_terminal)
    updated = task.updated(changes)
    tx.replace(updated, "cancel")
    return updated


def cancel_replaced(
    tx: Transaction,
    task_id: str,
    reason: str | None,
    replaced_by: Sequence[str],
    *,
    at_terminal: bool = True,
) -> Task:
    """Cancel a task whose work moved to `replaced_by`, recording them; stamped by `tx.now`.

    `replacing.move_dependents` then moves its dependents onto them.

    Args:
        tx: The open transaction.
        task_id: The task to cancel.
        reason: Why it is cancelled; required.
        replaced_by: The ids of the tasks that take over its work.
        at_terminal: Whether a person is at a terminal; a checkpoint refuses without one.

    Returns:
        The task after it moved to cancelled.
    """
    task = tx.get(task_id)
    changes = _cancel_changes(task, reason, tx.now(), tx.tasks, at_terminal=at_terminal)
    changes["replaced_by"] = list(replaced_by)
    updated = task.updated(changes)
    tx.replace(updated, "cancel")
    return updated


def reopen(
    tx: Transaction,
    task_id: str,
    reason: str | None,
    now: Callable[[], datetime] = utc_now,
    *,
    at_terminal: bool = True,
) -> Task:
    """Move a done task back to todo, recording why as a note.

    A checkpoint needs `at_terminal`, and loses its approval. A task depending on parked work is
    refused: it would come back open on a dependency nothing will ever close.

    Args:
        tx: The open transaction.
        task_id: The task to reopen.
        reason: Why it is reopened; required.
        now: The clock, replaced in tests.
        at_terminal: Whether a person is at a terminal; a checkpoint refuses without one.

    Returns:
        The task after it moved to todo.
    """
    text = _require_reason(reason, "reopen")
    task = tx.get(task_id)
    _check_person(task, "reopen", at_terminal=at_terminal)
    check_transition(task, Status.todo, via_reopen=True)
    stamp = now()
    changes = {
        "status": Status.todo,
        "done_at": None,
        "approval": None,
        "rounds": 0,
        "notes": _with_note(task, f"reopened: {text}", stamp),
        "updated_at": stamp,
    }
    updated = task.updated(changes)
    refuse_parked_dependencies(updated, updated.depends_on, tx.tasks)
    tx.replace(updated, "reopen")
    return updated


def add_note(
    tx: Transaction, task_id: str, text: str, now: Callable[[], datetime] = utc_now
) -> Task:
    """Append a timestamped note to a task.

    Args:
        tx: The open transaction.
        task_id: The task to note.
        text: The note; surrounding whitespace is dropped.
        now: The clock, replaced in tests.

    Returns:
        The task after the note is added.

    Raises:
        TpError: `E_USAGE` when the note is empty.
    """
    body = text.strip()
    if not body:
        raise TpError(
            ErrorCode.E_USAGE, "a note cannot be empty", hint='tp task note ID "what happened"'
        )
    task = tx.get(task_id)
    stamp = now()
    updated = task.updated({"notes": _with_note(task, body, stamp), "updated_at": stamp})
    tx.replace(updated, "note")
    return updated
