"""A person's task without steps: the `no-steps` warning.

A task only a person can do is written as a runbook whose steps sit under a `Steps` heading (see
the taskplan skill). `has_steps` looks for that heading, at level 2 or deeper and outside fenced
code (`refs.heading_index`); `needs_steps` applies it to open checkpoints and other open tasks
the owner must do (`transitions.effective_owner`); `missing_steps` turns
every such task into a `Problem` that `tp store check`, `tp task add` and `tp task edit` report as a warning,
never as an error.
"""

from collections.abc import Iterable

from .graph import Problem
from .models import CLOSED, Kind, Owner, Task, id_sort_key
from .parked import is_parked
from .refs import heading_index
from .transitions import effective_owner

NO_STEPS = "no-steps"
STEPS_WORD = "steps"
# `# Steps` is a document title, not a section of a task description.
MIN_LEVEL = 2


def _is_steps_heading(text: str) -> bool:
    """Return True when a heading's first word is `Steps`, ignoring case and a trailing colon."""
    words = text.split()
    if not words:
        return False
    return words[0].rstrip(":").lower() == STEPS_WORD


def has_steps(description: str) -> bool:
    """Return True when `description` has a `## Steps` heading, or a deeper one.

    Args:
        description: The task's description text.

    Returns:
        Whether a steps heading is there.
    """
    for heading in heading_index(description.splitlines()):
        if heading.level >= MIN_LEVEL and _is_steps_heading(heading.text):
            return True
    return False


def needs_steps(task: Task) -> bool:
    """Return True for an open task the owner must do whose description has no steps.

    A parked task is exempt: its steps are written when it comes back, and checked against the
    documentation of that day.

    Args:
        task: The task to test.

    Returns:
        Whether it is the owner's, still open, not parked, and lacks a steps section.
    """
    if effective_owner(task) is not Owner.human or task.status in CLOSED or is_parked(task):
        return False
    return not has_steps(task.description)


def _by_id(task: Task) -> tuple[str, int]:
    """Return the sort key of a task's id."""
    return id_sort_key(task.id)


def missing_steps(tasks: Iterable[Task]) -> list[Problem]:
    """Return a `no-steps` warning for each task that `needs_steps`, in id order.

    Args:
        tasks: The tasks to check.

    Returns:
        One problem per task that needs steps.
    """
    lacking = sorted((task for task in tasks if needs_steps(task)), key=_by_id)
    problems: list[Problem] = []
    for task in lacking:
        what = (
            f"checkpoint {task.id}"
            if task.kind is Kind.checkpoint
            else f"task {task.id} is the owner's but"
        )
        message = (
            f"{what} has no ### Steps section; write the person's steps in its "
            "description (see the taskplan skill's reference/owner.md)"
        )
        problems.append(Problem(NO_STEPS, task.id, message))
    return problems
