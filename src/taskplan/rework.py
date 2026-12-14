"""The rework task an override of done work adds (docs/spec-decisions.md).

When a decision on a done item is settled with a choice other than the one the work followed
(`decisions.in_force` before the change; a custom answer always differs), `needs_rework` says so
and `add_rework` adds an agent task, in the same transaction: titled after the decision, carrying
the item's verify and a description quoting both choices, under the item's milestone while that is
open and not the Parked one (`_home`), otherwise in the Inbox (`inbox.ensure_inbox`).
"""

from dataclasses import dataclass

from .creating import NewTask, Prefixes, add_task
from .decisions import in_force, option
from .docs import DocStore
from .inbox import ensure_inbox
from .models import CLOSED, Kind, Question, Status, Task, Via
from .parked import is_parked_milestone
from .store import Transaction


@dataclass(frozen=True)
class Workshop:
    """What adding a rework task needs from the project: its id prefixes and its docs."""

    prefixes: Prefixes
    docs: DocStore


def needs_rework(task: Task, before: Question, after: Question) -> bool:
    """Return True when settling `before` as `after` overrides work already done.

    Args:
        task: The item the decision is on, before the change.
        before: The decision as it stood.
        after: The decision as settled now.

    Returns:
        Whether the item is done and the new choice differs from the one in force.
    """
    if task.status is not Status.done or after.resolution is None:
        return False
    if after.resolution.via is Via.custom:
        return True
    return after.resolution.choice != in_force(before)


def _label(question: Question, key: str | None) -> str:
    """Return how an option reads, `b: Yours first`, or `no option` for none."""
    chosen = option(question, key) if key else None
    return f"{chosen.key}: {chosen.label}" if chosen else "no option"


def _description(task: Task, before: Question, after: Question) -> str:
    """Return the rework task's description: the question, the old and new choices, and why."""
    lines = [
        f"Decision {after.n} on {task.id} ({task.title}) was settled after the work closed.",
        "",
        f"- Question: {after.text}",
        f"- The work followed: {_label(before, in_force(before))}",
        f"- Now: {after.answer}",
    ]
    if after.resolution is not None and after.resolution.note:
        lines.append(f"- Why: {after.resolution.note}")
    lines.extend(["", f"Change what {task.id} built to match the new choice."])
    return "\n".join(lines)


def _home(tx: Transaction, task: Task, workshop: Workshop) -> str:
    """Return the milestone the rework goes under: the item's open one, else the Inbox."""
    parent = tx.tasks.get(task.parent) if task.parent else None
    if (
        parent is not None
        and parent.kind is Kind.milestone
        and parent.status not in CLOSED
        and not is_parked_milestone(parent)
    ):
        return parent.id
    return ensure_inbox(tx, workshop.prefixes.milestone, workshop.docs, tx.now).id


def add_rework(
    tx: Transaction, task: Task, before: Question, after: Question, workshop: Workshop
) -> Task:
    """Add the agent task that reworks `task` for the decision settled as `after`.

    Args:
        tx: The open transaction.
        task: The done item the decision is on.
        before: The decision as it stood.
        after: The decision as settled now.
        workshop: The project's id prefixes and docs.

    Returns:
        The rework task.
    """
    choice = after.answer or ""
    new = NewTask(
        title=f"Rework {task.id} for decision {after.n}: {choice}",
        parent=_home(tx, task, workshop),
        verify=task.verify,
        description=_description(task, before, after),
    )
    task_id = tx.allocate_id(workshop.prefixes.task)
    return add_task(tx, new, task_id, workshop.docs, tx.now)
