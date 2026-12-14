"""Checkpoints required after sensitive work: tags that need a person's review before work goes on.

With `checkpoint_after_tags = ["calc"]`, work carrying one of those tags needs a checkpoint after
it: a milestone with such a child needs a checkpoint that depends on the milestone, and such a task
outside any milestone needs one that depends on the task itself (`needs_checkpoint`).
`missing_checkpoints` is what `tp store check` reports, and `tp task add --from-file` prints as warnings. It
reads the stored tags, so a plan is checked as written; the path rules keep the tags current.

A task can become sensitive only at `tp task done`, through a tag the path rules imply. Then
`after_close`, in the same transaction that closes the task, either adds the checkpoint
(`auto_checkpoint = true`: `add_checkpoint_after`, which also makes every open task or milestone
that depended on the reviewed work depend on the new checkpoint) or returns a `missing-checkpoint`
warning for the output.
"""

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from .graph import Problem, ensure_acyclic
from .models import CLOSED, Kind, Status, Task, id_sort_key
from .store import Transaction


@dataclasses.dataclass(frozen=True)
class CheckpointPolicy:
    """The project's rule: which tags need a checkpoint, and whether `tp task done` adds one."""

    tags: tuple[str, ...] = ()
    auto: bool = False
    prefix: str = "C"


@dataclasses.dataclass(frozen=True)
class FollowUp:
    """What closing a task led to: a checkpoint added, or warnings."""

    added_checkpoint: str | None = None
    warnings: list[Problem] = dataclasses.field(default_factory=list)


def _sensitive(task: Task, tags: Sequence[str]) -> list[str]:
    """Return the tags of `task` that need a checkpoint after it."""
    if task.status is Status.cancelled or task.kind in {Kind.milestone, Kind.checkpoint}:
        return []
    return [tag for tag in task.tags if tag in tags]


def has_checkpoint_after(target_id: str, tasks: Mapping[str, Task]) -> bool:
    """Return True when a checkpoint that is not cancelled depends on `target_id`.

    Args:
        target_id: The id of the task or milestone to look for a checkpoint after.
        tasks: Every task by id.

    Returns:
        `True` when such a checkpoint exists.
    """
    return any(
        task.kind is Kind.checkpoint
        and task.status is not Status.cancelled
        and target_id in task.depends_on
        for task in tasks.values()
    )


def review_target(task: Task, tasks: Mapping[str, Task]) -> Task:
    """Return what a checkpoint after `task` reviews: its milestone, or the task itself.

    Args:
        task: The task that carries the sensitive tag.
        tasks: Every task by id, to find the task's milestone.

    Returns:
        The parent milestone when there is one, otherwise `task`.
    """
    parent = tasks.get(task.parent) if task.parent else None
    return parent if parent is not None else task


def _problem(target: Task, tags: Sequence[str]) -> Problem:
    """Return the `missing-checkpoint` problem for work reviewed at `target`."""
    noun = "milestone" if target.kind is Kind.milestone else "task"
    message = (
        f"{noun} {target.id} holds work tagged {', '.join(tags)} but no checkpoint depends on it; "
        f'add one: tp task add "Review {target.title}" --kind checkpoint --dep {target.id}'
    )
    return Problem("missing-checkpoint", target.id, message)


def missing_checkpoints(tasks: Mapping[str, Task], tags: Sequence[str]) -> list[Problem]:
    """Return a problem for each milestone or loose task whose tagged work has no checkpoint.

    Args:
        tasks: Every task by id.
        tags: The tags that need a checkpoint after them.

    Returns:
        One `missing-checkpoint` problem per unreviewed target, in id order; empty without `tags`.
    """
    if not tags:
        return []
    found: dict[str, list[str]] = {}
    for task_id in sorted(tasks, key=id_sort_key):
        task = tasks[task_id]
        hits = _sensitive(task, tags)
        target = review_target(task, tasks)
        if not hits or target.status is Status.cancelled:
            continue
        found.setdefault(target.id, [])
        found[target.id].extend(tag for tag in hits if tag not in found[target.id])
    unreviewed = [
        target_id
        for target_id in sorted(found, key=id_sort_key)
        if not has_checkpoint_after(target_id, tasks)
    ]
    return [_problem(tasks[target_id], found[target_id]) for target_id in unreviewed]


def add_checkpoint_after(
    tx: Transaction, target: Task, tags: Sequence[str], policy: CheckpointPolicy, stamp: datetime
) -> Task:
    """Add a checkpoint reviewing `target`, and make the open work that followed it wait for it.

    Args:
        tx: The open transaction.
        target: The milestone or task to review.
        tags: The sensitive tags that call for the review.
        policy: The checkpoint rule, for the id prefix.
        stamp: The time recorded on the new checkpoint and on the tasks edited.

    Returns:
        The new checkpoint.
    """
    checkpoint = Task(
        id=tx.allocate_id(policy.prefix),
        title=f"Review {target.title}: work tagged {', '.join(tags)}",
        kind=Kind.checkpoint,
        depends_on=[target.id],
        created_at=stamp,
        updated_at=stamp,
        status_since=stamp,
    )
    tx.add(checkpoint)
    for task_id in sorted(tx.tasks, key=id_sort_key):
        task = tx.tasks[task_id]
        waits = target.id in task.depends_on and task.kind is not Kind.checkpoint
        if task.id == checkpoint.id or task.status in CLOSED or not waits:
            continue
        deps = [*task.depends_on, checkpoint.id]
        tx.replace(task.updated({"depends_on": deps, "updated_at": stamp}), "edit")
    ensure_acyclic(tx.tasks)
    return checkpoint


def after_close(
    tx: Transaction,
    task: Task,
    implied: Sequence[str],
    policy: CheckpointPolicy,
    now: Callable[[], datetime],
) -> FollowUp:
    """After `task` closed having gained `implied` tags, add or ask for the checkpoint it needs.

    Args:
        tx: The open transaction that closed `task`.
        task: The task that closed.
        implied: The tags the path rules added to it.
        policy: Which tags need a checkpoint, and whether to add one.
        now: The clock, replaced in tests.

    Returns:
        The added checkpoint's id, or a `missing-checkpoint` warning, or nothing when none is needed.
    """
    tags = [tag for tag in implied if tag in policy.tags]
    if not tags:
        return FollowUp()
    target = review_target(task, tx.tasks)
    if has_checkpoint_after(target.id, tx.tasks):
        return FollowUp()
    if not policy.auto:
        return FollowUp(warnings=[_problem(target, tags)])
    checkpoint = add_checkpoint_after(tx, target, tags, policy, now())
    return FollowUp(added_checkpoint=checkpoint.id)
