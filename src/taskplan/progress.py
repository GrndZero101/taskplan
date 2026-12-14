"""How far a project has got: percent done over all its work, and over its focused milestones.

`project_progress` is the one entry point, and every view calls it (`tp status`, the board of
`tp status --all-projects`, `tp tree`), so none can disagree. It picks the work (`_is_work`:
every task but milestones, cancelled ones and parked ones), counts it into the overall figure
(`_count`), then does the same for the work whose parent is a focused milestone (`_focus`), and
counts the milestones done out of those not cancelled, the Parked milestone aside (`_milestones`):
a count, since milestones vary too much in size for a percent of them to mean much. Parked tasks
are counted apart, as cancelled ones are. `totals_of` sums the work and the milestones of several
projects for the board's total row. Nothing here renders or reads the disk.

The dataclasses' fields are the JSON (docs/spec-progress.md), so they serialise as they are.
"""

import dataclasses
from collections.abc import Iterable, Mapping

from .frees import behind_owner
from .models import Kind, Status, Task, id_sort_key
from .parked import is_parked, is_parked_milestone


@dataclasses.dataclass(frozen=True)
class Figure:
    """Work done out of the work counted, what is left, and the floored percent (None of none)."""

    done: int
    total: int
    left: int
    percent: int | None


@dataclasses.dataclass(frozen=True)
class Count:
    """How many are done out of how many: the milestones."""

    done: int
    total: int


# A count of nothing: the default for a figure an older caller does not give.
NO_COUNT = Count(done=0, total=0)


def _added(first: Count, second: Count) -> Count:
    """Return two counts summed."""
    return Count(done=first.done + second.done, total=first.total + second.total)


@dataclasses.dataclass(frozen=True)
class Focus:
    """The focused milestones, and the figure over the work under them."""

    milestones: list[str]
    done: int
    total: int
    left: int
    percent: int | None

    @property
    def figure(self) -> Figure:
        """Return the figure without the milestones."""
        return Figure(self.done, self.total, self.left, self.percent)


@dataclasses.dataclass(frozen=True)
class Progress:
    """A project's overall figure, how many tasks were cancelled, and its focus figure if any."""

    done: int
    total: int
    left: int
    percent: int | None
    cancelled: int
    milestones: Count
    focus: Focus | None
    # Parked tasks, which count in no figure (docs/spec-parked.md).
    parked: int = 0
    # The checkpoints among the work, and the open work waiting on the owner's items.
    checkpoints: Count = NO_COUNT
    behind_owner: int = 0

    @property
    def overall(self) -> Figure:
        """Return the overall figure alone."""
        return Figure(self.done, self.total, self.left, self.percent)


@dataclasses.dataclass(frozen=True)
class Totals:
    """Several projects' work and milestones together: the board's total row."""

    done: int
    total: int
    left: int
    percent: int | None
    milestones: Count
    checkpoints: Count = NO_COUNT
    behind_owner: int = 0

    @property
    def overall(self) -> Figure:
        """Return the work's figure alone."""
        return Figure(self.done, self.total, self.left, self.percent)

    @property
    def tasks(self) -> Count:
        """Return the work that is not a checkpoint: the summary strip's Tasks."""
        return Count(self.done - self.checkpoints.done, self.total - self.checkpoints.total)


def percent_of(done: int, total: int) -> int | None:
    """Return `done` as a floored percent of `total`, so only all done reads 100; None of 0.

    Args:
        done: How many are done.
        total: How many there are.

    Returns:
        The percent, rounded down; None when `total` is 0.
    """
    if total == 0:
        return None
    return 100 * done // total


def _figure(done: int, total: int) -> Figure:
    """Return the figure for `done` out of `total`."""
    return Figure(done=done, total=total, left=total - done, percent=percent_of(done, total))


def _is_work(task: Task) -> bool:
    """Return True for a task counted as work: not a milestone, not cancelled, not parked."""
    if task.kind is Kind.milestone or is_parked(task):
        return False
    return task.status is not Status.cancelled


def _count(tasks: Iterable[Task]) -> Figure:
    """Return the figure over the work among `tasks`."""
    work = [task for task in tasks if _is_work(task)]
    done = sum(1 for task in work if task.status is Status.done)
    return _figure(done, len(work))


def _focus(tasks: Mapping[str, Task]) -> Focus | None:
    """Return the figure over the children of every focused milestone, or None if none is."""
    focused = [task.id for task in tasks.values() if task.kind is Kind.milestone and task.focus]
    if not focused:
        return None
    milestones = sorted(focused, key=id_sort_key)
    wanted = frozenset(milestones)
    figure = _count(task for task in tasks.values() if task.parent in wanted)
    return Focus(milestones, figure.done, figure.total, figure.left, figure.percent)


def _milestones(tasks: Iterable[Task]) -> Count:
    """Return the milestones done, out of those not cancelled; the Parked milestone is none."""
    open_or_done = [
        task
        for task in tasks
        if task.kind is Kind.milestone
        and task.status is not Status.cancelled
        and not is_parked_milestone(task)
    ]
    done = sum(1 for task in open_or_done if task.status is Status.done)
    return Count(done=done, total=len(open_or_done))


def _checkpoints(tasks: Iterable[Task]) -> Count:
    """Return the checkpoints done, out of those counted as work."""
    counted = [task for task in tasks if task.kind is Kind.checkpoint and _is_work(task)]
    done = sum(1 for task in counted if task.status is Status.done)
    return Count(done=done, total=len(counted))


def project_progress(tasks: Mapping[str, Task]) -> Progress:
    """Return the project's overall and focus progress over `tasks`, keyed by id.

    Args:
        tasks: Every task in the project, by id.

    Returns:
        The work done and left, cancelled count, milestones, and focus figure if any.
    """
    cancelled = sum(
        1
        for task in tasks.values()
        if task.kind is not Kind.milestone and task.status is Status.cancelled
    )
    overall = _count(tasks.values())
    parked = sum(1 for task in tasks.values() if is_parked(task))
    return Progress(
        done=overall.done,
        total=overall.total,
        left=overall.left,
        percent=overall.percent,
        cancelled=cancelled,
        milestones=_milestones(tasks.values()),
        focus=_focus(tasks),
        parked=parked,
        checkpoints=_checkpoints(tasks.values()),
        behind_owner=behind_owner(tasks),
    )


def totals_of(projects: Iterable[Progress]) -> Totals:
    """Return the work and milestones of several projects together, for the board's total row.

    Args:
        projects: Each project's progress.

    Returns:
        The summed work, milestones, checkpoints and work behind the owner, with a fresh percent.
    """
    work = NO_COUNT
    milestones = NO_COUNT
    checkpoints = NO_COUNT
    behind = 0
    for progress in projects:
        work = _added(work, Count(done=progress.done, total=progress.total))
        milestones = _added(milestones, progress.milestones)
        checkpoints = _added(checkpoints, progress.checkpoints)
        behind += progress.behind_owner
    figure = _figure(work.done, work.total)
    return Totals(
        done=figure.done,
        total=figure.total,
        left=figure.left,
        percent=figure.percent,
        milestones=milestones,
        checkpoints=checkpoints,
        behind_owner=behind,
    )
