"""Draw the board of `tp status --all-projects`: one row per project, a total, then what is missing.

`status_view` is the entry point. It sets aside the projects without a plan (`without_plan`),
which get one line rather than rows, and builds the table (`_status_table`) twice at most: wide,
with each Milestones cell carrying its percent (`3/7 ◑  42%`), and, when that does not fit the
console, narrow (`3/7`). Each readable project's cells come from `_project_cells`; the percents
take their colour and pie from `render.progress`. Every part of a cell is padded to the widest
in its column (`_Layout`: the widest fraction; four characters for a percent), so fractions, pies
and percents each line up down the table. Under the table go its tasks, checkpoints and what is
the owner's (`counts_line`), the untracked projects, then why each unreadable one
could not be read.
"""

import dataclasses
from typing import Any

from rich.console import Console, Group
from rich.measure import Measurement
from rich.table import Table
from rich.text import Text

from ..config import Icons
from ..errors import ErrorCode
from ..progress import Count, Figure, Progress, Totals, percent_of
from .progress import coloured_bar, percent_badge, percent_style, percent_text
from .summary import summary_parts

STATUS_COLUMNS = (
    "Project",
    "Group",
    "Done",
    "Left",
    "Milestones",
    "Focus",
    "You",
    "Agents",
    "Blocked",
    "Held",
)
TOTAL_LABEL = "all projects"
# The columns after Done hold short numbers, which never need to wrap.
NUMBER_COLUMNS = frozenset(STATUS_COLUMNS[3:])
NO_VALUE = Text("-", style="dim")
# A width no terminal reaches, to measure a table at its natural width.
UNBOUNDED = 10_000
# `100%` is the longest percent; shorter ones are padded to it so they line up.
PERCENT_WIDTH = 4
# Between the parts of the line under the table, as on the summary strip.
SUMMARY_GAP = "   "


@dataclasses.dataclass(frozen=True)
class _Layout:
    """How the cells of one table are drawn: the icons, the wide form, the fractions' width."""

    icons: Icons
    wide: bool
    # The widest `done/total` in the table, so the parts after it line up.
    fraction_width: int


def _done_cell(figure: Figure, icons: Icons) -> Text:
    """Return the bar and the percent, `██░░░░░░  25%`, both in the percent's colour."""
    words = Text(f"{percent_text(figure.percent):>{PERCENT_WIDTH}}")
    words.stylize(percent_style(figure.percent))
    return Text.assemble(coloured_bar(figure, icons), " ", words)


def _fraction(count: Count) -> str:
    """Return `3/7`: how many are done out of how many."""
    return f"{count.done}/{count.total}"


def _milestones_cell(count: Count, layout: _Layout) -> Text:
    """Return `3/7`, and when wide its percent, ` 3/7 ◑  42%`, padded to line up; `-` if none."""
    if not count.total:
        return NO_VALUE
    if not layout.wide:
        return Text(_fraction(count))
    fraction = _fraction(count).rjust(layout.fraction_width)
    percent = percent_of(count.done, count.total)
    badge = percent_badge(percent, layout.icons, width=PERCENT_WIDTH)
    return Text.assemble(fraction, " ", badge)


def _focus_cell(progress: Progress, icons: Icons) -> Text:
    """Return the focus percent with its pie, padded to line up, or `-` when nothing is focused."""
    if progress.focus is None:
        return NO_VALUE
    return percent_badge(progress.focus.percent, icons, width=PERCENT_WIDTH)


def _project_cells(status: dict[str, Any], layout: _Layout) -> list[Text | str]:
    """Return a readable project's cells after its name and group."""
    progress: Progress = status["progress"]
    return [
        _done_cell(progress.overall, layout.icons),
        str(progress.left),
        _milestones_cell(progress.milestones, layout),
        _focus_cell(progress, layout.icons),
        str(status["yours"]),
        str(status["agents"]),
        str(status["blocked_or_stuck"]),
        str(status["held"]),
    ]


def _fraction_width(rows: list[dict[str, Any]], totals: Totals) -> int:
    """Return the widest milestone fraction among the readable rows and the total."""
    counts = [row["status"]["progress"].milestones for row in rows if row["available"]]
    counts.append(totals.milestones)
    return max(len(_fraction(count)) for count in counts)


def without_plan(row: dict[str, Any]) -> bool:
    """Return True for a registered project with no store to read: no `.plan/`, or no root.

    Args:
        row: One project's row of the board.

    Returns:
        True when the row is unavailable with `E_PROJECT_UNAVAILABLE`.
    """
    return not row["available"] and row["error"]["code"] == ErrorCode.E_PROJECT_UNAVAILABLE


def _empty_table(rows: list[dict[str, Any]]) -> Table:
    """Return the table with its columns and no rows.

    No rules between columns: they cost a character each. Every row stays one line: a narrow
    terminal cuts Group short first, never a project's name.
    """
    table = Table(box=None, pad_edge=False, collapse_padding=True, header_style="bold")
    longest = max([len(TOTAL_LABEL), *(len(row["name"]) for row in rows)])
    for column in STATUS_COLUMNS:
        if column in NUMBER_COLUMNS:
            table.add_column(column, justify="right", no_wrap=True, min_width=len(column))
        elif column == "Project":
            table.add_column(column, no_wrap=True, min_width=longest)
        elif column == "Done":
            table.add_column(column, no_wrap=True)
        else:
            table.add_column(column, no_wrap=True, overflow="ellipsis")
    return table


def _status_table(rows: list[dict[str, Any]], totals: Totals, layout: _Layout) -> Table:
    """Return one row per project: progress, left, milestones, focus, who holds its work; a total."""
    table = _empty_table(rows)
    for row in rows:
        group = row["group"] or ""
        if not row["available"]:
            table.add_row(row["name"], group, Text("unreadable", style="dim"))
            continue
        table.add_row(row["name"], group, *_project_cells(row["status"], layout))
    table.add_row(
        Text(TOTAL_LABEL, style="bold"),
        "",
        _done_cell(totals.overall, layout.icons),
        Text(str(totals.left), style="bold"),
        _milestones_cell(totals.milestones, layout),
    )
    return table


def _fitted_table(
    rows: list[dict[str, Any]], totals: Totals, icons: Icons, console: Console
) -> Table:
    """Return the wide table when it fits the console, else the narrow one."""
    fraction_width = _fraction_width(rows, totals)
    wide = _status_table(rows, totals, _Layout(icons, wide=True, fraction_width=fraction_width))
    # Measured without a limit: `console.measure` clamps to the width, so everything would fit.
    unbounded = console.options.update_width(UNBOUNDED)
    if Measurement.get(console, unbounded, wide).maximum <= console.width:
        return wide
    narrow = _Layout(icons, wide=False, fraction_width=fraction_width)
    return _status_table(rows, totals, narrow)


def counts_line(rows: list[dict[str, Any]], totals: Totals) -> Text:
    """Return the line under the board: its tasks and checkpoints, and what is the owner's.

    The words are the Projects tab's summary strip's (`render.summary.summary_parts`).

    Args:
        rows: One row per project; the readable ones' `yours` are summed.
        totals: The work summed over every readable project.

    Returns:
        `Tasks 342/590 (57%)   Checkpoints 15/27 (55%)   Yours 30 now · holding 17 of 260 left
        (6%)`, without the owner's part when nothing is theirs.
    """
    yours = sum(row["status"]["yours"] for row in rows if row["available"])
    return Text(SUMMARY_GAP.join(summary_parts(totals, yours=yours)), style="dim")


def status_view(
    rows: list[dict[str, Any]], totals: Totals, icons: Icons, console: Console
) -> Group:
    """Return the table and its counts line, the projects without a plan, then why each is broken.

    A project without a plan is not broken, only not tracked yet, so it gets no row of its own.

    Args:
        rows: One row per project.
        totals: The work and milestones summed over every readable project.
        icons: The icon set to draw from.
        console: The console the table must fit, by width.

    Returns:
        The renderable group.
    """
    shown = [row for row in rows if not without_plan(row)]
    untracked = [row["name"] for row in rows if without_plan(row)]
    lines = [Text(f"without a plan: {', '.join(untracked)}", style="dim")] if untracked else []
    broken = [row for row in shown if not row["available"]]
    reasons = [Text(f"{row['name']}: {row['error']['message']}", style="dim") for row in broken]
    table = _fitted_table(shown, totals, icons, console)
    return Group(table, counts_line(shown, totals), *lines, *reasons)
