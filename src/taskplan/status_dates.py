"""When a task entered its status, and a task's dates in words.

`Task.updated` stamps `status_since` on every change of status, and `store.Transaction.add` on a
new task, so a store written by this `tp` carries it. An older store does not: on its first write
`store.Store._commit` calls `filled_status_since`, which reads the last status change of each task
from the event log (`status_changes`) and falls back to `entered_status`'s estimate. A read before
that write uses `entered_status` alone: `status_since`, else `done_at` for a done task, `started_at`
for one in progress, else `updated_at`.

`dates_text` words a task's dates for `tp task show` and `tp ui`'s detail pane: when it was created,
how long ago it was updated, when it started, and how long it has stood in its status (`age_text`).
The clock is a parameter.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from .models import Event, Status, Task

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR


def entered_status(task: Task) -> datetime:
    """Return when `task` entered its status, or the best estimate a task without it allows.

    Args:
        task: The task.

    Returns:
        `status_since`, else `done_at` when done, `started_at` when doing, else `updated_at`.
    """
    if task.status_since is not None:
        return task.status_since
    if task.status is Status.done and task.done_at is not None:
        return task.done_at
    if task.status is Status.doing and task.started_at is not None:
        return task.started_at
    return task.updated_at


def status_changes(events: Iterable[Event]) -> dict[str, datetime]:
    """Return the time of each target's last event that set a status.

    Args:
        events: The event log, oldest first.

    Returns:
        The time, by target id.
    """
    changes: dict[str, datetime] = {}
    for event in events:
        if event.after is not None and "status" in event.after:
            changes[event.target] = event.ts
    return changes


def filled_status_since(tasks: Mapping[str, Task], events: Iterable[Event]) -> dict[str, Task]:
    """Return every task lacking `status_since` with it filled in, from the log or estimated.

    Args:
        tasks: Every task, by id.
        events: The event log, oldest first.

    Returns:
        The filled-in tasks, by id; the tasks that had it are not among them.
    """
    changes = status_changes(events)
    filled: dict[str, Task] = {}
    for task in tasks.values():
        if task.status_since is not None:
            continue
        since = changes.get(task.id) or entered_status(task)
        filled[task.id] = task.model_copy(update={"status_since": since})
    return filled


def age_text(span: timedelta) -> str:
    """Return a span as its largest whole unit: `9d`, `3h`, `12m`, or `now` under a minute.

    Args:
        span: How long.

    Returns:
        The span in words.
    """
    seconds = int(span.total_seconds())
    if seconds >= DAY:
        return f"{seconds // DAY}d"
    if seconds >= HOUR:
        return f"{seconds // HOUR}h"
    if seconds >= MINUTE:
        return f"{seconds // MINUTE}m"
    return "now"


def _day(stamp: datetime, now: datetime) -> str:
    """Return `3 Dec`, with the year when it is not `now`'s: `4 Nov 2025`."""
    day = f"{stamp.day} {stamp:%b}"
    return day if stamp.year == now.year else f"{day} {stamp.year}"


def _ago(stamp: datetime, now: datetime) -> str:
    """Return how long before `now` `stamp` was: `2d ago`, or `just now`."""
    age = age_text(now - stamp)
    return "just now" if age == "now" else f"{age} ago"


def dates_text(task: Task, now: datetime) -> str:
    """Return a task's dates in one line: `Created 1 Dec · Updated 2d ago · Started 2 Dec · Blocked 9d`.

    Args:
        task: The task.
        now: The time the ages are measured to.

    Returns:
        Created and updated always; started when it was; its status and how long it has stood
        in it, for any status but todo.
    """
    parts = [f"Created {_day(task.created_at, now)}", f"Updated {_ago(task.updated_at, now)}"]
    if task.started_at is not None:
        parts.append(f"Started {_day(task.started_at, now)}")
    if task.status is not Status.todo:
        stood = age_text(now - entered_status(task))
        parts.append(f"{task.status.capitalize()} {stood}")
    return " · ".join(parts)
