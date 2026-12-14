"""The insights panel's figures, with no Textual: what `i` in `tp ui` shows.

`build_insights` reads the projects the panel covers (`overview.listed_projects` under the
Projects tab's show) and returns an `Insights`: its title's label (`Overall`, or `Shown` when some
are left out), the measures (`_measures`: done, milestones, tasks, checkpoints and what the owner
holds, from `progress.totals_of`), the projects where the owner is the bottleneck
(`_bottlenecks`, most held first), the owner's items that free the most (`_first`, the merged
queue's "now" order), each registry group's figure (`_groups`), and, measured to the clock it is
given, what this week closed and added and what is stuck (`insights_week`). `insights_text`
words them.
"""

import dataclasses
from datetime import datetime

from ..counts import holder_counts
from ..models import utc_now
from ..progress import Count, Progress, project_progress, totals_of
from .data import ProjectSnapshot, Snapshot
from .insights_week import StuckItem, Week, stuck_of, week_of
from .overview import listed_projects
from .overview_groups import NO_GROUP
from .sorting import ProjectsShow

OVERALL = "Overall"
SHOWN = "Shown"
# Each list section shows at most this many rows.
TOP = 5


@dataclasses.dataclass(frozen=True)
class Measure:
    """One bar of the panel: a name, how many are done out of how many, and a word after."""

    name: str
    count: Count
    unit: str = ""


@dataclasses.dataclass(frozen=True)
class Bottleneck:
    """A project where the owner holds work: their items now, and the work behind them."""

    project: str
    yours: int
    behind: int


@dataclasses.dataclass(frozen=True)
class FirstItem:
    """One of the owner's items to act on now, and how much closing it frees."""

    id: str
    title: str
    frees: int


@dataclasses.dataclass(frozen=True)
class GroupFigure:
    """A registry group's work done out of its work."""

    name: str
    count: Count


@dataclasses.dataclass(frozen=True)
class Insights:
    """Everything the panel shows, section by section; an empty list, or no week, is left out."""

    label: str
    measures: list[Measure]
    bottlenecks: list[Bottleneck]
    first: list[FirstItem]
    groups: list[GroupFigure]
    week: Week | None = None
    stuck: list[StuckItem] = dataclasses.field(default_factory=list)


def _label(snapshot: Snapshot, show: ProjectsShow) -> str:
    """Return `Overall` when every registered project is covered, else `Shown`."""
    return SHOWN if snapshot.groups or show is ProjectsShow.yours else OVERALL


def _measures(progresses: list[Progress]) -> list[Measure]:
    """Return the panel's bars: done, milestones, tasks, checkpoints, and what the owner holds."""
    totals = totals_of(progresses)
    return [
        Measure("Done", Count(totals.done, totals.total)),
        Measure("Milestones", totals.milestones),
        Measure("Tasks", totals.tasks),
        Measure("Checkpoints", totals.checkpoints),
        Measure("You hold", Count(totals.behind_owner, totals.left), "left"),
    ]


def _bottleneck_order(item: Bottleneck) -> tuple[int, str]:
    """Return the sort key of a bottleneck: the most work held first, then by name."""
    return -item.behind, item.project


def _bottlenecks(projects: list[ProjectSnapshot], progresses: list[Progress]) -> list[Bottleneck]:
    """Return the projects whose work waits on the owner, the most held first, at most `TOP`."""
    found: list[Bottleneck] = []
    for project, progress in zip(projects, progresses, strict=True):
        if not progress.behind_owner:
            continue
        yours = holder_counts(project.tasks, project.held).yours
        found.append(Bottleneck(project.name, yours, progress.behind_owner))
    return sorted(found, key=_bottleneck_order)[:TOP]


def _first(snapshot: Snapshot, names: set[str]) -> list[FirstItem]:
    """Return the owner's items to act on now in the covered projects, the most freeing first."""
    items = [item for item in snapshot.queue.now if item.project in names]
    return [FirstItem(item.id, item.title, item.frees) for item in items[:TOP]]


def _groups(projects: list[ProjectSnapshot], progresses: list[Progress]) -> list[GroupFigure]:
    """Return each registry group's figure, by name, the ungrouped last."""
    by_group: dict[str, list[Progress]] = {}
    for project, progress in zip(projects, progresses, strict=True):
        by_group.setdefault(project.group or NO_GROUP, []).append(progress)
    named = sorted(name for name in by_group if name != NO_GROUP)
    if NO_GROUP in by_group:
        named.append(NO_GROUP)
    figures: list[GroupFigure] = []
    for name in named:
        totals = totals_of(by_group[name])
        figures.append(GroupFigure(name, Count(totals.done, totals.total)))
    return figures


def build_insights(snapshot: Snapshot, show: ProjectsShow, now: datetime | None = None) -> Insights:
    """Return the insights over the projects the Projects tab lists under `show`.

    Args:
        snapshot: The loaded projects.
        show: Which projects the Projects tab lists; any other tab passes `tracked`.
        now: The clock this week and each stuck task's age are measured to; the current time
            when `None`.

    Returns:
        The panel's label, measures, bottlenecks, first items, groups, week and stuck tasks.
    """
    clock = now or utc_now()
    projects = listed_projects(snapshot, show)
    progresses = [project_progress(project.tasks) for project in projects]
    names = {project.name for project in projects}
    return Insights(
        label=_label(snapshot, show),
        measures=_measures(progresses),
        bottlenecks=_bottlenecks(projects, progresses),
        first=_first(snapshot, names),
        groups=_groups(projects, progresses),
        week=week_of(projects, clock),
        stuck=stuck_of(projects, clock),
    )
