"""The summary strip at the top of the Projects tab: how far the listed projects have got together.

`summary_line` sums `progress.project_progress` of each project the tab lists
(`overview.listed_projects`) with `progress.totals_of`, the sum `tp status --all-projects` prints
as its total, and the owner's items to act on now (`counts.holder_counts`, as Mine lists them).
It words them as a label, the bar and percent, the milestones counted with their percent
(`render.summary.counted`), then `render.summary.summary_parts`, which the board's line under its
table says too. The label is `Overall` when every registered project is listed, `Shown`
when `v` or the snapshot's groups leave some out (docs/spec-progress.md).
"""

from rich.text import Text

from ..config import Icons
from ..counts import holder_counts
from ..progress import project_progress, totals_of
from ..render.progress import coloured_bar, percent_style, percent_text
from ..render.summary import counted, summary_parts
from .data import Snapshot
from .overview import listed_projects
from .sorting import ProjectsShow

OVERALL = "Overall"
SHOWN = "Shown"
GAP = "   "


def _label(snapshot: Snapshot, show: ProjectsShow) -> str:
    """Return `Overall` when every registered project is listed, else `Shown`."""
    if snapshot.groups or show is ProjectsShow.yours:
        return SHOWN
    return OVERALL


def summary_line(snapshot: Snapshot, show: ProjectsShow) -> Text:
    """Return the summary strip for the projects the Projects tab lists under `show`.

    Args:
        snapshot: The loaded projects.
        show: Which projects the tab lists.

    Returns:
        `Overall  ███░░░░░ 33%   Milestones 0/1   Tasks 1/2 (50%)   Checkpoints 0/1   Yours
        1 now · holding 1 of 2 left (50%)`, the bar and percent in the percent's colour.
    """
    projects = listed_projects(snapshot, show)
    totals = totals_of([project_progress(project.tasks) for project in projects])
    yours = sum(holder_counts(project.tasks, project.held).yours for project in projects)
    parts = [counted("Milestones", totals.milestones), *summary_parts(totals, yours=yours)]
    line = Text(_label(snapshot, show), style="bold")
    line.append("  ")
    line.append_text(coloured_bar(totals.overall, Icons.unicode))
    line.append(f" {percent_text(totals.percent)}", style=percent_style(totals.percent))
    line.append(GAP + GAP.join(parts))
    return line
