"""The insights panel's two figures in time: what this week closed and added, and what is stuck.

`week_of` counts, over the projects the panel covers, the work done and the work created in the
`WEEK` before the clock; milestones are left out, as they close and open with their work.
`stuck_of` finds the tasks that have stood still too long, by when each entered its status
(`status_dates.entered_status`): doing past `DOING_LIMIT`, blocked past `BLOCKED_LIMIT`, the
longest first. `insights.build_insights` calls both with the clock it was given.
"""

import dataclasses
from collections.abc import Iterable
from datetime import datetime, timedelta

from ..actions import qualified
from ..models import Kind, Status, Task
from ..status_dates import entered_status
from .data import ProjectSnapshot

WEEK = timedelta(days=7)
DOING_LIMIT = timedelta(days=7)
BLOCKED_LIMIT = timedelta(days=14)
LIMITS = {Status.doing: DOING_LIMIT, Status.blocked: BLOCKED_LIMIT}
# The stuck section lists at most this many tasks.
TOP = 5


@dataclasses.dataclass(frozen=True)
class Week:
    """How much work the last seven days closed and added."""

    closed: int
    added: int


@dataclasses.dataclass(frozen=True)
class StuckItem:
    """A task that has stood in its status too long."""

    id: str
    title: str
    status: Status
    age: timedelta


def _work(projects: Iterable[ProjectSnapshot]) -> Iterable[tuple[str, Task]]:
    """Yield each project's name beside each of its tasks and checkpoints, milestones left out."""
    for project in projects:
        for task in project.tasks.values():
            if task.kind is not Kind.milestone:
                yield project.name, task


def week_of(projects: list[ProjectSnapshot], now: datetime) -> Week | None:
    """Return the work done and created in the week before `now`, or None for a quiet week.

    Args:
        projects: The projects the panel covers.
        now: The clock the week ends at.

    Returns:
        How many tasks and checkpoints were done and created since `now - WEEK`; None when both
        are nought, so the panel leaves the section out.
    """
    since = now - WEEK
    closed = 0
    added = 0
    for _, task in _work(projects):
        if task.status is Status.done and task.done_at is not None and task.done_at >= since:
            closed += 1
        if task.created_at >= since:
            added += 1
    if not closed and not added:
        return None
    return Week(closed, added)


def _age_order(item: StuckItem) -> tuple[timedelta, str]:
    """Return the sort key of a stuck task: the longest stood still first, then by id."""
    return -item.age, item.id


def stuck_of(projects: list[ProjectSnapshot], now: datetime) -> list[StuckItem]:
    """Return the tasks doing longer than `DOING_LIMIT` or blocked longer than `BLOCKED_LIMIT`.

    Args:
        projects: The projects the panel covers.
        now: The clock each task's age is measured to.

    Returns:
        At most `TOP` of them, the longest stood still first, each qualified by its project.
    """
    found: list[StuckItem] = []
    for project, task in _work(projects):
        limit = LIMITS.get(task.status)
        if limit is None:
            continue
        age = now - entered_status(task)
        if age > limit:
            found.append(StuckItem(qualified(project, task.id), task.title, task.status, age))
    return sorted(found, key=_age_order)[:TOP]
