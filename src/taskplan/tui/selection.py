"""Which request each TUI key builds for the selected task, with no Textual.

Each function takes the `Selected` task and returns the request its key would run, or a sentence
saying why the key does not apply, which the app shows in place of acting. Keys that need text
(`answers`, `note`) return the request with empty text for the app to fill in from an input.
"""

import dataclasses
from collections.abc import Mapping
from pathlib import Path

from ..actions import (
    AddNote,
    Answer,
    Approve,
    Done,
    FixDependency,
    Focus,
    Open,
    SetPriority,
    Unblock,
    Unfocus,
    qualified,
)
from ..launching import Target
from ..models import CLOSED, Kind, Owner, Status, Task
from ..preconditions import approve_refusal, done_refusal, unblock_refusal
from ..questions import owner_pending
from ..taskstate import cancelled_dependency
from ..transitions import effective_owner
from ..waits import WaitState


@dataclasses.dataclass(frozen=True)
class Selected:
    """The task under the cursor, the project it lives in, and every task of that project."""

    project: str
    task: Task
    tasks: Mapping[str, Task]
    unmet: Mapping[str, list[WaitState]] = dataclasses.field(default_factory=dict)


def qualified_id(selected: Selected) -> str:
    """Return the selected task's id, qualified by its project.

    Args:
        selected: The task under the cursor.

    Returns:
        Such as `api:T-0012`.
    """
    return qualified(selected.project, selected.task.id)


def approve(selected: Selected) -> Approve | str:
    """Return the approval of a checkpoint, or why there is none.

    Args:
        selected: The task under the cursor.

    Returns:
        The `Approve` request, or the reason the task cannot be approved.
    """
    task = selected.task
    if task.kind is not Kind.checkpoint or task.status in CLOSED:
        return "only an open checkpoint can be approved"
    refused = approve_refusal(task, selected.tasks, selected.unmet)
    if refused is not None:
        return refused.message
    return Approve(selected.project, task.id)


def done(selected: Selected) -> Done | str:
    """Return finishing the owner's own task, or why not; a todo task is closed directly.

    Args:
        selected: The task under the cursor.

    Returns:
        The `Done` request, or the reason the task cannot be finished here.
    """
    task = selected.task
    if task.kind is Kind.checkpoint:
        return "a checkpoint is approved with a, not finished with d"
    if effective_owner(task) is not Owner.human:
        return "d finishes only your own tasks; the agent finishes its own"
    if task.status in CLOSED:
        return f"{task.id} is already {task.status}"
    refused = done_refusal(task, selected.tasks, selected.unmet)
    if refused is not None:
        return refused.message
    return Done(selected.project, task.id, force_start=task.status is Status.todo)


def answers(selected: Selected) -> list[Answer] | str:
    """Return one answer per open question, text to fill in, or why there is none.

    Args:
        selected: The task under the cursor.

    Returns:
        One `Answer` per open question, or the reason there is none.
    """
    task = selected.task
    asked = owner_pending(task)
    if not asked:
        return f"{task.id} has no open question"
    return [Answer(selected.project, task.id, question.n, "") for question in asked]


def note(selected: Selected) -> AddNote:
    """Return a note on the task, text to fill in.

    Args:
        selected: The task under the cursor.

    Returns:
        The `AddNote` request, with empty text.
    """
    return AddNote(selected.project, selected.task.id, "")


def unblock(selected: Selected) -> Unblock | str:
    """Return unblocking the task, or why not.

    Args:
        selected: The task under the cursor.

    Returns:
        The `Unblock` request, or the reason the task is not blocked.
    """
    task = selected.task
    refused = unblock_refusal(task)
    if refused is not None:
        return refused.message
    return Unblock(selected.project, task.id)


def focus(selected: Selected) -> Focus | Unfocus | str:
    """Return focusing the task's milestone (or the milestone itself), or clearing its focus.

    Args:
        selected: The task under the cursor.

    Returns:
        `Focus` or `Unfocus` for the milestone, or the reason the task has none.
    """
    task = selected.task
    milestone = task if task.kind is Kind.milestone else selected.tasks.get(task.parent or "")
    if milestone is None:
        return f"{task.id} is in no milestone"
    if milestone.focus:
        return Unfocus(selected.project, (milestone.id,))
    return Focus(selected.project, (milestone.id,))


def priority(selected: Selected, value: int) -> SetPriority:
    """Return setting the task's priority to `value`.

    Args:
        selected: The task under the cursor.
        value: The new priority.

    Returns:
        The `SetPriority` request.
    """
    return SetPriority(selected.project, selected.task.id, value)


def fixes(selected: Selected) -> list[FixDependency] | str:
    """Return the fixes for a dependency on a cancelled task: its replacements first, then a drop.

    Args:
        selected: The task under the cursor.

    Returns:
        The `FixDependency` requests, or the reason the task waits on no cancelled task.
    """
    task = selected.task
    cancelled = cancelled_dependency(task, selected.tasks)
    if cancelled is None:
        return f"{task.id} waits on no cancelled task"
    drop = FixDependency(selected.project, task.id, cancelled.id)
    if not cancelled.replaced_by:
        return [drop]
    swap = dataclasses.replace(drop, add=tuple(cancelled.replaced_by))
    return [swap, drop]


def open_(selected: Selected, target: Target, link: int = 1, directory: Path | None = None) -> Open:
    """Return a launch of `target` on the task.

    Args:
        selected: The task under the cursor.
        target: What to open the task in.
        link: Which of the task's links to open.
        directory: Where to start it, when not the project root.

    Returns:
        The `Open` request.
    """
    return Open(selected.project, selected.task.id, target, link=link, directory=directory)
