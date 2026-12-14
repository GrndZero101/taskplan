"""The Projects tab's groups under the group order: headings, folds, and a row's group; no Textual.

The flow: `overview.overview_rows` makes a `Member` per project and, under `Order.group`, hands them
to `group_rows` with the groups folded now. `group_rows` takes the groups in name order, the
ungrouped last (`_group_names`), and for each lays out its heading (`_heading`): the fold glyph, the
group's name and project count, and its roll-up, summed from the members' progress
(`progress.totals_of`) and You counts, in the Done, Miles and You columns; it takes the style of
its worst project's state (`standing.worst`). A folded group stops
there; an open one adds its projects in name order, each indented beneath the heading
(`_indented`).

The screen reads the rest: `group_above` is the group a row is, or sits under, which `←` folds and
`→` unfolds; `resting_row` is where the cursor rests after the rows are laid out again, which may
now be a heading.
"""

from collections.abc import Sequence
from typing import NamedTuple

from rich.text import Text

from ..progress import Progress, totals_of
from .rows import HEADING, Row
from .sorting import Figures, Sort
from .standing import DEFAULT_STANDING_PALETTE, Standing, StandingPalette, worst

NO_GROUP = "(no group)"
FOLDED = "▸ "
OPEN = "▾ "
INDENT = "  "
HEADING_STYLE = "bold"
_NONE = "-"


class Member(NamedTuple):
    """One project's row, the group it sits in, its figures, and its progress when readable."""

    group: str  # "" for the ungrouped
    row: Row
    figures: Figures
    progress: Progress | None  # None for a project that could not be read, or has no plan
    standing: Standing | None = None  # None for one that could not be read, or has no plan


def heading_key(group: str) -> str:
    """Return the row key of `group`'s heading; "" is the ungrouped.

    Args:
        group: The registry group's name.

    Returns:
        `#<group>`, or `#` for the ungrouped.
    """
    return f"{HEADING}{group}"


def _projects(count: int) -> str:
    """Return `1 project` or `N projects`."""
    return f"{count} project" if count == 1 else f"{count} projects"


def _heading_style(members: list[Member], palette: StandingPalette) -> str:
    """Return a heading's style: bold, in the style of its worst project's state, if any."""
    found = worst(member.standing for member in members if member.standing is not None)
    return HEADING_STYLE if found is None else f"{HEADING_STYLE} {palette.style(found)}"


def _heading(group: str, members: list[Member], palette: StandingPalette, *, folded: bool) -> Row:
    """Return `group`'s heading row: glyph, name and count, then its summed Done, Miles and You."""
    glyph = FOLDED if folded else OPEN
    name = group or NO_GROUP
    style = _heading_style(members, palette)
    title = Text(f"{glyph}{name} · {_projects(len(members))}", style=style)
    progresses = [member.progress for member in members if member.progress is not None]
    totals = totals_of(progresses)
    done = _NONE if totals.percent is None else f"{totals.percent}%"
    count = totals.milestones
    miles = f"{count.done}/{count.total}" if count.total else _NONE
    yours = sum(member.figures.yours for member in members)
    cells = (title, Text(done, style=style), miles, Text(str(yours), style=HEADING_STYLE))
    blanks = ("",) * (len(members[0].row.cells) - len(cells))
    return Row(heading_key(group), (*cells, *blanks))


def _indented(row: Row) -> Row:
    """Return `row` with its first cell, the project's name, indented beneath its heading."""
    first = row.cells[0]
    name = Text(INDENT).append_text(first) if isinstance(first, Text) else f"{INDENT}{first}"
    return Row(row.key, (name, *row.cells[1:]))


def _by_name(member: Member) -> str:
    """Return a member's project name, the key members of a group are put in order by."""
    return member.figures.name


def _group_names(members: list[Member], sort: Sort) -> list[str]:
    """Return the groups that have a row, in name order, with "" (no group) last."""
    found = {member.group for member in members}
    named = sorted((group for group in found if group), reverse=sort.reverse)
    return [*named, ""] if "" in found else named


def group_rows(
    members: list[Member],
    sort: Sort,
    folded: frozenset[str],
    palette: StandingPalette = DEFAULT_STANDING_PALETTE,
) -> list[Row]:
    """Return each group's heading, then, unless it is folded, its projects indented beneath.

    Args:
        members: Every project's row, readable or not, with its group.
        sort: The sort; its direction orders the groups and each group's projects by name.
        folded: The groups folded now; "" is the ungrouped.
        palette: The style of each state; a heading takes its worst project's.

    Returns:
        The rows, groups in name order with the ungrouped last.
    """
    rows: list[Row] = []
    for group in _group_names(members, sort):
        inside = sorted(
            (member for member in members if member.group == group),
            key=_by_name,
            reverse=sort.reverse,
        )
        shut = group in folded
        rows.append(_heading(group, inside, palette, folded=shut))
        if not shut:
            rows += [_indented(member.row) for member in inside]
    return rows


def group_above(keys: Sequence[str], key: str | None) -> str | None:
    """Return the group row `key` is the heading of, or sits under.

    Args:
        keys: The table's row keys, in display order.
        key: The row key under the cursor, or None for an empty table.

    Returns:
        The group's name, "" for the ungrouped, or None when no heading is at or above the row.
    """
    if key is None or key not in keys:
        return None
    for row in range(keys.index(key), -1, -1):
        if keys[row].startswith(HEADING):
            return keys[row].removeprefix(HEADING)
    return None


def resting_row(keys: Sequence[str], kept: str | None) -> int | None:
    """Return where the cursor rests after the rows are laid out again; a heading may hold it.

    Args:
        keys: The table's row keys, in display order.
        kept: The key the cursor was on, or asked to land on; None for neither.

    Returns:
        The kept row while it is still there, else the first project row, else the first row;
        None when there are no rows.
    """
    if kept is not None and kept in keys:
        return keys.index(kept)
    for row, key in enumerate(keys):
        if not key.startswith(HEADING):
            return row
    return 0 if keys else None
