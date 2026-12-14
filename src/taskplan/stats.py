"""`tp store stats`: measures of closed tasks, per tag, kind, milestone, closing actor or meta value.

Flow of `compute_stats`:

1. `closed_tasks` keeps the done tasks, those closed at or after `since`, and with `run` only
   those whose `done` event carried that run's id;
2. `group_keys` puts each in its groups: every tag it has (`(untagged)` for none), its kind, its
   milestone (`(none)`), the actor of the event that closed it (`closers`), or the value of a
   `meta` key; without `by`, one group, `all`;
3. `_measure` totals each group: tasks closed, the median and total time from `started_at` to
   `done_at` (tasks never started are not timed), fix rounds, failed sign-offs, skipped
   verifies, and the sum of each `stats_meta_keys` value that parses as a decimal (`_meta_sum`;
   others are counted as `ignored`).

A project that sets `TP_ACTOR` to a role and model, such as `builder/model-a`, gets numbers per
role with `--by actor`.
"""

import dataclasses
import statistics
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .errors import ErrorCode, TpError
from .gate import SKIPPED_TAG
from .models import Event, Status, Task, id_sort_key

BY_CHOICES = ("tag", "kind", "parent", "actor")
META_PREFIX = "meta:"
NONE_GROUP = "(none)"
UNTAGGED = "(untagged)"
ALL = "all"


@dataclasses.dataclass(frozen=True)
class MetaSum:
    """The sum of one meta key's numeric values, and how many values were not numbers."""

    total: float
    counted: int
    ignored: int


@dataclasses.dataclass(frozen=True)
class GroupStats:
    """The measures of one group of closed tasks."""

    group: str
    closed: int
    timed: int
    median_s: float | None
    total_s: float
    rounds_median: float | None
    rounds_total: int
    failed_signoffs: int
    skipped_verifies: int
    meta: dict[str, MetaSum]


@dataclasses.dataclass(frozen=True)
class StatsQuery:
    """What `tp store stats` was asked: how to group, from when, in which run, which meta keys."""

    by: str | None = None
    since: datetime | None = None
    run: str | None = None
    meta_keys: tuple[str, ...] = ()


def check_by(by: str | None) -> None:
    """Raise `E_USAGE` for a grouping `tp store stats` does not know.

    Args:
        by: The `--by` value; None means no grouping.

    Raises:
        TpError: `E_USAGE` when `by` is not `tag`, `kind`, `parent`, `actor` or `meta:KEY`.
    """
    if (
        by is None
        or by in BY_CHOICES
        or (by.startswith(META_PREFIX) and len(by) > len(META_PREFIX))
    ):
        return
    raise TpError(
        ErrorCode.E_USAGE,
        f"--by {by} is not a grouping",
        details={"by": by},
        hint="use tag, kind, parent, actor or meta:KEY",
    )


def closers(events: Sequence[Event]) -> dict[str, Event]:
    """Return, per task, the latest `done` event: the one that closed it as it stands.

    Args:
        events: The audit events, oldest first.

    Returns:
        The latest `done` event of each task, by task id.
    """
    found: dict[str, Event] = {}
    for event in events:
        if event.action == "done":
            found[event.target] = event
    return found


def closed_tasks(
    tasks: Mapping[str, Task], closing: Mapping[str, Event], query: StatsQuery
) -> list[Task]:
    """Return the done tasks the query covers, sorted by id.

    Args:
        tasks: Every task in the store, by id.
        closing: The event that closed each task, by task id.
        query: The `since` and `run` filters.

    Returns:
        The done tasks closed since `query.since` and in `query.run`, when those are set.
    """
    kept: list[Task] = []
    for task_id in sorted(tasks, key=id_sort_key):
        task = tasks[task_id]
        if task.status is not Status.done or task.done_at is None:
            continue
        if query.since is not None and task.done_at < query.since:
            continue
        event = closing.get(task_id)
        if query.run is not None and (event is None or event.run != query.run):
            continue
        kept.append(task)
    return kept


def group_keys(task: Task, by: str | None, closing: Mapping[str, Event]) -> list[str]:
    """Return the groups `task` counts in.

    Args:
        task: The task to place.
        by: The grouping, or None for a single group.
        closing: The event that closed each task, by task id.

    Returns:
        The group names; a task counts once per tag when grouped by tag.
    """
    if by is None:
        return [ALL]
    if by == "tag":
        return list(task.tags) or [UNTAGGED]
    if by == "kind":
        return [str(task.kind)]
    if by == "parent":
        return [task.parent or NONE_GROUP]
    if by == "actor":
        event = closing.get(task.id)
        return [event.actor if event is not None else NONE_GROUP]
    value = task.meta.get(by.removeprefix(META_PREFIX))
    return [NONE_GROUP if value is None else str(value)]


def _decimal(value: object) -> Decimal | None:
    """Return `value` as a decimal when it is a number or a numeric string, else None."""
    if isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation:
        return None


def _meta_sum(tasks: Sequence[Task], key: str) -> MetaSum:
    """Return the sum of `key` over `tasks`, counting the values that are not numbers."""
    total = Decimal(0)
    counted = 0
    ignored = 0
    for task in tasks:
        if key not in task.meta:
            continue
        number = _decimal(task.meta[key])
        if number is None or not number.is_finite():
            ignored += 1
            continue
        total += number
        counted += 1
    return MetaSum(total=float(total), counted=counted, ignored=ignored)


def _durations(tasks: Sequence[Task]) -> list[float]:
    """Return the seconds from start to close of each task that was started."""
    timed = [task for task in tasks if task.started_at is not None and task.done_at is not None]
    return [_seconds(task) for task in timed]


def _seconds(task: Task) -> float:
    """Return the seconds from a task's start to its close; 0 when either is missing."""
    if task.started_at is None or task.done_at is None:
        return 0.0
    return (task.done_at - task.started_at).total_seconds()


def _failed_signoffs(tasks: Sequence[Task]) -> int:
    """Return how many sign-offs on `tasks` failed."""
    failed = 0
    for task in tasks:
        failed += sum(1 for attestation in task.attestations if not attestation.passed)
    return failed


def _measure(group: str, tasks: Sequence[Task], meta_keys: Sequence[str]) -> GroupStats:
    """Return the measures of one group."""
    durations = _durations(tasks)
    rounds = [task.rounds for task in tasks]
    failed = _failed_signoffs(tasks)
    return GroupStats(
        group=group,
        closed=len(tasks),
        timed=len(durations),
        median_s=statistics.median(durations) if durations else None,
        total_s=sum(durations),
        rounds_median=statistics.median(rounds) if rounds else None,
        rounds_total=sum(rounds),
        failed_signoffs=failed,
        skipped_verifies=sum(1 for task in tasks if SKIPPED_TAG in task.tags),
        meta={key: _meta_sum(tasks, key) for key in meta_keys},
    )


def compute_stats(
    tasks: Mapping[str, Task], events: Sequence[Event], query: StatsQuery
) -> list[GroupStats]:
    """Return the measures of each group of closed tasks, groups sorted by name.

    Args:
        tasks: Every task in the store, by id.
        events: The audit events, oldest first.
        query: What to group by and which closed tasks to cover.

    Returns:
        One `GroupStats` per group.
    """
    check_by(query.by)
    closing = closers(events)
    groups: dict[str, list[Task]] = {}
    for task in closed_tasks(tasks, closing, query):
        for key in group_keys(task, query.by, closing):
            groups.setdefault(key, []).append(task)
    return [_measure(name, groups[name], query.meta_keys) for name in sorted(groups)]
