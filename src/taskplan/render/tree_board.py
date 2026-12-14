"""Draw the tree board of `tp tree --all-projects`: each project's line, then its milestones.

`tree_board_view` is the entry point. Like the status board it sets aside the projects without a
plan (`board.without_plan`) for one line at the end. Each readable project gets its `tp tree`
line (`progress.project_line`) and one line per milestone (`_milestone_line`): the id, the bar
in its percent's colour and `done/total` come first, padded to the widest on the whole board
(`_Widths`), so they line up from one project to the next; the title, the focus mark and the
health (`tree.health_parts`) follow and are cut short on a narrow screen. With `focus_only`, a
project with nothing focused is named on a `nothing focused:` line instead of shown. With
`lines` (`render.lines`), each project's milestones hang off its line by `├─` and `└─`. An
unreadable project is a dim line with why.
"""

import dataclasses
from typing import Any

from rich.console import Group
from rich.text import Text

from ..config import Icons
from ..progress import Progress as ProjectProgress
from ..progress import percent_of
from ..tree_board import MilestoneLine
from .board import without_plan
from .lines import Connectors, Indent, child_indents
from .progress import ASCII_EMPTY, ASCII_FULL, bar, percent_style, project_line
from .tree import health_parts

# Without lines a milestone is indented two under its project.
PLAIN = Indent(head="  ", body="  ")


@dataclasses.dataclass(frozen=True)
class _Widths:
    """The widths every milestone line pads to: its id, and its `done/total`."""

    id: int
    fraction: int


def _fraction(line: MilestoneLine) -> str:
    """Return a milestone's `done/total`."""
    return f"{line.progress.done}/{line.progress.total}"


def _widths(rows: list[dict[str, Any]]) -> _Widths:
    """Return the widest id and fraction among every milestone on the board."""
    lines: list[MilestoneLine] = []
    for row in rows:
        if row["available"]:
            lines.extend(row["tree"]["milestones"])
    ids = [len(line.id) for line in lines]
    fractions = [len(_fraction(line)) for line in lines]
    return _Widths(id=max(ids, default=0), fraction=max(fractions, default=0))


def _bar(line: MilestoneLine, icons: Icons) -> Text:
    """Return the milestone's bar in its percent's colour; `#` and `-` in ASCII."""
    done = line.progress.done
    total = line.progress.total
    if icons is Icons.ascii:
        drawn = bar(done, total, full=ASCII_FULL, empty=ASCII_EMPTY)
    else:
        drawn = bar(done, total)
    return Text(drawn, style=percent_style(percent_of(done, total)))


def _milestone_line(line: MilestoneLine, widths: _Widths, icons: Icons, prefix: str) -> Text:
    """Return `  M-0003  ███░░░░░ 3/8  Identity ★ · agent: 2 doing · blocked: 1`.

    `prefix` goes first: two spaces, or with lines the milestone's branch, `├─ ` or `└─ `.
    """
    text = Text.assemble(
        prefix,
        Text(line.id.ljust(widths.id), style="bold"),
        "  ",
        _bar(line, icons),
        " ",
        _fraction(line).rjust(widths.fraction),
        "  ",
        line.title,
    )
    if line.focus:
        text.append(" ★", style="bold yellow")
    if line.status != "todo":
        text.append(f" ({line.status})", style="dim")
    health = health_parts(line.health)
    if health:
        text.append(" · " + " · ".join(health))
    text.no_wrap = True
    text.overflow = "ellipsis"
    return text


def _project_parts(
    row: dict[str, Any], widths: _Widths, icons: Icons, lines: Connectors | None
) -> list[Text]:
    """Return a readable project's line, then a line per milestone, hanging off it with `lines`."""
    progress: ProjectProgress = row["tree"]["progress"]
    if progress.total:
        head = project_line(row["name"], progress, icons)
    else:
        head = Text.assemble(Text(row["name"], style="bold"), Text("  no work yet", style="dim"))
    head.no_wrap = True
    head.overflow = "ellipsis"
    milestones: list[MilestoneLine] = row["tree"]["milestones"]
    indents = child_indents(len(milestones), lines, plain=PLAIN)
    drawn = [
        _milestone_line(line, widths, icons, indent.head)
        for line, indent in zip(milestones, indents, strict=True)
    ]
    return [head, *drawn]


def _unreadable(row: dict[str, Any]) -> Text:
    """Return a dim line naming a project that could not be read, and why."""
    return Text(f"{row['name']}  unreadable: {row['error']['message']}", style="dim")


def tree_board_view(
    rows: list[dict[str, Any]], icons: Icons, *, focus_only: bool, lines: Connectors | None = None
) -> Group:
    """Return every project's line and milestones, then the projects left out and why.

    Args:
        rows: One row per project.
        icons: The icon set to draw from.
        focus_only: Whether to leave out the projects with no focused milestone.
        lines: The connector glyphs, or None for plain indentation.

    Returns:
        The renderable group.
    """
    shown = [row for row in rows if not without_plan(row)]
    widths = _widths(shown)
    parts: list[Text] = []
    unfocused: list[str] = []
    for row in shown:
        if not row["available"]:
            parts.append(_unreadable(row))
        elif focus_only and not row["tree"]["milestones"]:
            unfocused.append(row["name"])
        else:
            parts.extend(_project_parts(row, widths, icons, lines))
    if unfocused:
        parts.append(Text(f"nothing focused: {', '.join(unfocused)}", style="dim"))
    untracked = [row["name"] for row in rows if without_plan(row)]
    if untracked:
        parts.append(Text(f"without a plan: {', '.join(untracked)}", style="dim"))
    return Group(*parts)
