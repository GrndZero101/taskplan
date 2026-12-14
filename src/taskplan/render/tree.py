"""Draw a `tree.Tree` for a terminal: a heading and health line per milestone, then its rows.

`render_tree` opens with the project's line (`progress.project_line`), then walks the milestones;
each gets a heading (`_heading`) and a health line (`_health_line`, its bar in its percent's
colour), and, when shown in full (`_expanded`: focused, or `expand_all`), a grid of rows
(`_rows`): the folded done line, the open children, then the gates. Each row is a glyph, the id,
the title cut to the width with `…`, the state label (`label_of`) and `you` for the owner's
states. Done and cancelled rows fold into one line unless the tree was built `with_done`. With
`Icons.ascii`, glyphs fall back to `[x] [ ] [?] [G]`. With `lines` (`render.lines`), the
milestones and the `(no milestone)` group hang off the project's line by `├─` and `└─`, and a
shown milestone's rows off it: `child_indents` gives each its prefix, and `_Drawing` carries the
glyphs and lines down. A stuck task's `tp task edit` fix follows the grid
on its own line, wrapped rather than cut, since the replacement ids are the point of it.
"""

import dataclasses

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ..config import Icons
from ..progress import percent_of
from ..taskstate import YOURS, State
from ..tree import Health, MilestoneNode, Progress, Scope, Tree, TreeRow, health_of
from .lines import Connectors, Indent, child_indents
from .progress import bar, percent_style, project_line

WAITS_SHOWN = 3
LABEL_MAX = 32
LABEL_MIN = 20
TITLE_MIN = 12
UNICODE = {"done": "✓", "open": "○", "yours": "◇", "gate": "◆", "bar": "█", "empty": "░"}
ASCII = {"done": "[x]", "open": "[ ]", "yours": "[?]", "gate": "[G]", "bar": "#", "empty": "-"}
STYLES: dict[State, str] = {
    State.ready: "green",
    State.doing: "cyan",
    State.human: "magenta",
    State.awaiting_approval: "magenta",
    State.needs_decision: "magenta",
    State.blocked: "red",
    State.stuck: "red",
    State.waiting: "yellow",
    State.held: "yellow",
    State.done: "dim",
    State.cancelled: "dim",
    State.parked: "dim",
}


def _waits_label(ids: list[str]) -> str:
    """Return `waits on A, B, C`, cut after three with how many more."""
    shown = ", ".join(ids[:WAITS_SHOWN])
    more = f" +{len(ids) - WAITS_SHOWN}" if len(ids) > WAITS_SHOWN else ""
    return f"waits on {shown}{more}"


def label_of(row: TreeRow) -> str:
    """Return the state label of a row, as the spec's table words it.

    Args:
        row: The task's row of the tree.

    Returns:
        The label, such as `waits on T-0001` or `yours`.
    """
    state = row.state
    if state in {State.waiting, State.held}:
        return _waits_label(row.waits_on)
    if state is State.blocked:
        return f"blocked: {row.blocked_reason or ''}".rstrip()
    if state is State.stuck:
        cancelled = row.cancelled_dependency
        return f"stuck: {cancelled} cancelled" if cancelled else "stuck"
    if state is State.human:
        return "yours · doing" if row.status == "doing" else "yours"
    return str(state).replace("_", " ")


def _glyph(row: TreeRow, glyphs: dict[str, str], *, gate: bool) -> str:
    """Return a row's glyph: done, gate, the owner's, or open."""
    if row.state in {State.done, State.cancelled}:
        return glyphs["done"]
    if gate:
        return glyphs["gate"]
    return glyphs["yours"] if row.state in YOURS else glyphs["open"]


def _bar(progress: Progress, glyphs: dict[str, str]) -> Text:
    """Return the progress bar in `glyphs` and in its percent's colour."""
    drawn = bar(progress.done, progress.total, full=glyphs["bar"], empty=glyphs["empty"])
    return Text(drawn, style=percent_style(percent_of(progress.done, progress.total)))


def _scope_text(scope: Scope) -> str:
    """Return `scope 8 at focus · +3 since 2026-11-30`, or `scope unknown`."""
    if scope.focused_at is None or scope.at_focus is None:
        return "scope unknown"
    since = scope.focused_at.date().isoformat()
    return f"scope {scope.at_focus} at focus · +{scope.added_since} since {since}"


def health_parts(health: Health) -> list[str]:
    """Return the non-empty buckets: agent's ready, doing, waiting; the owner's; blocked.

    Args:
        health: The counts of tasks by who must act.

    Returns:
        One phrase per non-empty bucket.
    """
    agent = [
        f"{count} {name}"
        for count, name in (
            (health.ready, "ready"),
            (health.doing, "doing"),
            (health.waiting, "waiting"),
        )
        if count
    ]
    parts = [f"agent: {' · '.join(agent)}"] if agent else []
    if health.human:
        parts.append(f"you: {health.human}")
    if health.blocked:
        parts.append(f"blocked: {health.blocked}")
    return parts


@dataclasses.dataclass(frozen=True)
class _Drawing:
    """How the tree is drawn: its glyphs, and its lines, if any (`render.lines`)."""

    glyphs: dict[str, str]
    lines: Connectors | None


# Without lines a group's heading starts the line, and what follows it is indented two.
PLAIN = Indent(head="", body="  ")
# Without lines a row starts where its group's body does.
PLAIN_ROW = Indent(head="", body="")


def _health_line(
    progress: Progress, health: Health, scope: Scope | None, glyphs: dict[str, str], indent: str
) -> Text:
    """Return the line under a heading: bar, done/total, buckets, and a focused one's scope."""
    parts = [f"{progress.done}/{progress.total}", *health_parts(health)]
    if progress.parked:
        parts.append(f"{progress.parked} parked")
    if scope is not None:
        parts.append(_scope_text(scope))
    line = Text.assemble(indent, _bar(progress, glyphs), " ", " · ".join(parts))
    line.no_wrap = True
    line.overflow = "ellipsis"
    return line


def _heading(node: MilestoneNode, indent: str) -> Text:
    """Return a milestone's heading: id, title, and the focus mark."""
    text = Text(indent, no_wrap=True, overflow="ellipsis")
    text.append(node.id, style="bold")
    text.append(f" {node.title}")
    if node.focus:
        text.append("  ★ focus", style="bold yellow")
    if node.status != "todo":
        text.append(f"  ({node.status})", style="dim")
    return text


def _folded(progress: Progress, glyphs: dict[str, str]) -> str:
    """Return the one line done and cancelled rows fold into, or empty."""
    parts = []
    if progress.done:
        parts.append(f"{progress.done} done")
    if progress.cancelled:
        parts.append(f"{progress.cancelled} cancelled")
    return f"{glyphs['done']} {' · '.join(parts)}" if parts else ""


def _grid(rows: list[TreeRow], labels: list[str], glyph_width: int) -> Table:
    """Return the grid rows go in: glyph, id, title (cut to fit), label, `you`.

    The fixed columns get their widths up front, so only the title gives way on a narrow screen.
    `glyph_width` is the glyph column's, its indent and lines included.
    """
    id_width = max((len(row.id) for row in rows), default=1)
    label_width = min(max((len(label) for label in labels), default=1), LABEL_MIN)
    grid = Table.grid(padding=(0, 1), expand=True)
    grid.add_column(no_wrap=True, min_width=glyph_width)
    grid.add_column(no_wrap=True, style="bold", min_width=id_width)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis", min_width=TITLE_MIN)
    grid.add_column(no_wrap=True, overflow="ellipsis", min_width=label_width, max_width=LABEL_MAX)
    grid.add_column(no_wrap=True, min_width=3)
    return grid


def _label(row: TreeRow, *, gate: bool) -> str:
    """Return a row's label; a gate's says so first."""
    return f"gate · {label_of(row)}" if gate else label_of(row)


def _rows(
    children: list[TreeRow], gates: list[TreeRow], folded: str, drawing: _Drawing, body: str
) -> list[RenderableType]:
    """Return a shown milestone's folded done line, then a grid of children and gates.

    `body` is what goes before every line under the milestone's heading; with lines, each row
    adds its own branch after it.
    """
    marked = [(row, False) for row in children] + [(row, True) for row in gates]
    labels = [_label(row, gate=gate) for row, gate in marked]
    shows_closed = any(row.state in {State.done, State.cancelled} for row, _ in marked)
    shows_folded = bool(folded) and not shows_closed
    count = len(marked) + (1 if shows_folded else 0)
    indents = iter(child_indents(count, drawing.lines, plain=PLAIN_ROW))
    parts: list[RenderableType] = []
    if shows_folded:
        prefix = body + next(indents).head
        parts.append(Text(f"{prefix}{folded}", style="dim", no_wrap=True, overflow="ellipsis"))
    if not marked:
        return parts
    prefixes = [body + next(indents).head for _ in marked]
    glyph_width = len(prefixes[0]) + len(drawing.glyphs["done"])
    grid = _grid([row for row, _ in marked], labels, glyph_width)
    for (row, gate), label, prefix in zip(marked, labels, prefixes, strict=True):
        you = "you" if row.state in YOURS else ""
        glyph = f"{prefix}{_glyph(row, drawing.glyphs, gate=gate)}"
        grid.add_row(glyph, row.id, row.title, Text(label, style=STYLES.get(row.state, "")), you)
    parts.append(grid)
    for row, _ in marked:
        if row.fix:
            parts.append(Text(f"{body}  fix {row.id}: {row.fix}", style="dim", overflow="fold"))
    return parts


def _milestone_parts(
    node: MilestoneNode, drawing: _Drawing, indent: Indent, *, expanded: bool
) -> list[RenderableType]:
    """Return a milestone's heading, health line and, when expanded, its rows."""
    parts: list[RenderableType] = [
        _heading(node, indent.head),
        _health_line(node.progress, node.health, node.scope, drawing.glyphs, indent.body),
    ]
    if expanded:
        folded = _folded(node.progress, drawing.glyphs)
        parts.extend(_rows(node.children, node.gates, folded, drawing, indent.body))
    return parts


def _has_unparented(tree: Tree) -> bool:
    """Return True when the tree has a `(no milestone)` group to show."""
    return bool(tree.unparented) or bool(tree.unparented_progress.total)


def _unparented_parts(
    tree: Tree, drawing: _Drawing, indent: Indent, *, expanded: bool
) -> list[RenderableType]:
    """Return the `(no milestone)` group, folded like an unfocused milestone."""
    progress = tree.unparented_progress
    health = health_of(tree.unparented)
    parts: list[RenderableType] = [
        Text.assemble(indent.head, Text("(no milestone)", style="bold")),
        _health_line(progress, health, None, drawing.glyphs, indent.body),
    ]
    if expanded:
        folded = _folded(progress, drawing.glyphs)
        parts.extend(_rows(tree.unparented, [], folded, drawing, indent.body))
    return parts


def render_tree(
    tree: Tree,
    *,
    expand_all: bool,
    icons: Icons,
    name: str = "project",
    lines: Connectors | None = None,
) -> RenderableType:
    """Return the tree for a terminal: the project's line, focused milestones in full, others folded.

    With `lines`, every milestone and the `(no milestone)` group hang off the project's line, and
    a shown milestone's rows off it.

    Args:
        tree: The tree to draw.
        expand_all: Whether to show every milestone in full, not only the focused ones.
        icons: The icon set to draw from.
        name: The project's name, for its first line.
        lines: The connector glyphs, or None for plain indentation.

    Returns:
        The renderable tree.
    """
    drawing = _Drawing(ASCII if icons is Icons.ascii else UNICODE, lines)
    parts: list[RenderableType] = []
    if tree.progress.total:
        line = project_line(name, tree.progress, icons)
        line.no_wrap = True
        line.overflow = "ellipsis"
        parts.append(line)
    loose = _has_unparented(tree)
    indents = child_indents(len(tree.milestones) + int(loose), lines, plain=PLAIN)
    for node, indent in zip(tree.milestones, indents, strict=False):
        parts.extend(_milestone_parts(node, drawing, indent, expanded=expand_all or node.focus))
    if loose:
        parts.extend(_unparented_parts(tree, drawing, indents[-1], expanded=expand_all))
    if not parts:
        parts.append(Text("no milestones or tasks yet; `tp task add` adds one"))
    return Group(*parts)
