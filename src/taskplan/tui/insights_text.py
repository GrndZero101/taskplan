"""The insights panel's words: each section of an `insights.Insights` as lines of rich text.

`measure_line` draws one bar of the panel, long (`WIDE` cells) and in its percent's colour, with
the percent and `done of total`; `bottleneck_line` a project the owner holds work in, its bar
scaled to the most held; `group_line` a registry group's figure; `first_label` one of the owner's
items as the panel's list offers it; `week_line` what this week closed and added; `stuck_line` a
task that has stood still, with its status and how long. `heading` titles a section. The screen
(`insights_screen.InsightsScreen`) lays these out; nothing here needs Textual.
"""

from rich.text import Text

from ..progress import Count, percent_of
from ..render.progress import bar, percent_style, percent_text
from ..status_dates import age_text
from .insights import Bottleneck, FirstItem, GroupFigure, Measure
from .insights_week import StuckItem, Week

WIDE = 24
NARROW = 8
NAME_WIDTH = 12
PROJECT_WIDTH = 18
# A title longer than this is cut, so one long title does not widen the panel.
TITLE_WIDTH = 56
# A stuck task's line carries its project, status and age too, so its title is cut shorter.
STUCK_TITLE_WIDTH = 40


def heading(title: str) -> Text:
    """Return a section's title, bold.

    Args:
        title: The section's name.

    Returns:
        The title as text.
    """
    return Text(title, style="bold")


def _figure(count: Count, cells: int) -> Text:
    """Return the bar and percent of `count`, in its percent's colour; `-` for nothing."""
    percent = percent_of(count.done, count.total)
    drawn = bar(count.done, count.total, cells=cells)
    return Text(f"{drawn} {percent_text(percent):>4}", style=percent_style(percent))


def measure_line(measure: Measure) -> Text:
    """Return one bar of the panel: `Tasks        ██████░░…  58%   328 of 564`.

    Args:
        measure: The figure to draw.

    Returns:
        The line.
    """
    line = Text(f"{measure.name:<{NAME_WIDTH}} ")
    line.append_text(_figure(measure.count, WIDE))
    unit = f" {measure.unit}" if measure.unit else ""
    line.append(f"   {measure.count.done:>4} of {measure.count.total}{unit}")
    return line


def bottleneck_line(item: Bottleneck, most: int) -> Text:
    """Return a project the owner holds work in: `platform  6 now · holding 12  ██████`.

    Args:
        item: The project and its figures.
        most: The most work any listed project holds, which a full bar stands for.

    Returns:
        The line.
    """
    words = f"  {item.project:<{PROJECT_WIDTH}} {item.yours} now · holding {item.behind:<4}"
    line = Text(words)
    line.append(bar(item.behind, most, cells=NARROW).rstrip("░"), style="bold")
    return line


def group_line(group: GroupFigure) -> Text:
    """Return a registry group's figure: `  trust        ███████░  61%   11 of 18`.

    Args:
        group: The group and its work.

    Returns:
        The line.
    """
    line = Text(f"  {group.name:<{NAME_WIDTH}} ")
    line.append_text(_figure(group.count, NARROW))
    line.append(f"   {group.count.done} of {group.count.total}")
    return line


def first_label(item: FirstItem) -> str:
    """Return one of the owner's items as the panel lists it: `ID  Title  frees N`.

    Args:
        item: The item.

    Returns:
        The label.
    """
    return f"{item.id}  {_cut(item.title)}  · frees {item.frees}"


def _cut(title: str, width: int = TITLE_WIDTH) -> str:
    """Return `title`, cut to `width` with an ellipsis when it is longer."""
    return title if len(title) <= width else f"{title[: width - 1]}…"


def week_line(week: Week) -> Text:
    """Return what this week closed and added: `  12 closed · 30 added`.

    Args:
        week: The week's figures.

    Returns:
        The line.
    """
    return Text(f"  {week.closed} closed · {week.added} added")


def stuck_line(item: StuckItem) -> Text:
    """Return a task that has stood still: `  api:T-0007  Title  · blocked 20d`, the age bold.

    Args:
        item: The task, its status and how long it has stood in it.

    Returns:
        The line.
    """
    line = Text(f"  {item.id}  {_cut(item.title, STUCK_TITLE_WIDTH)}  · {item.status.value} ")
    line.append(age_text(item.age), style="bold")
    return line
