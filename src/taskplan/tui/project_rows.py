"""The project tab's one tree as table rows, with no Textual: filters, folds, and finding a row.

The flow: the screen builds a project's tree once per read (`data.project_tree`, done work
included) and asks `project_rows` for the rows whenever the filter or a fold changes.
`project_rows` cuts the tree into groups (`_groups`): each milestone with its tasks, children then
gates, as `tp tree` lists them, then the tasks under no milestone. Every row is keyed by its
qualified id; an id met again, such as a gate listed under its milestone and among the loose
tasks, is keyed `#n` from its second time on, as Unlock's rows are (`_Keys`). For each group,
`_lay_group` keeps the tasks the filter shows (`shows`), and adds rows to a `_Laying`, which holds
one filter and set of folds: the milestone's row when the milestone shows (`_milestone_kept`),
folded with `(N)`, the count hidden, or followed by its task rows; the loose tasks under the
`NOT_UNDER_KEY` heading (`_lay_loose`). A second `_Laying` with everything shown and nothing folded
counts the total. Cells are `Text`, coloured from a
`Palette`, which the screen fills from the theme (`palette_from`); colour is never the only signal,
since the word is always in the cell.

The rest serves the screen: `default_folded` picks the folds a project first opens with; `locate`
finds the row Enter came from, unfolding its milestone or noting that the filter hides it;
`ProjectRows.yours` flags the rows `]` and `[` stop on (`is_yours`: open, the owner's, as
`yours.next_yours` reads them); `showing_line` the title line's count, and
`empty_line` what the detail pane says when the filter shows nothing; `row_task` the task a row
names.
"""

import dataclasses
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import NamedTuple

from rich.text import Text

from ..models import Owner, Status
from ..taskstate import State
from ..tree import MilestoneNode, Tree, TreeRow
from .overview import HEADING_PREFIX
from .rows import Row

PROJECT_COLUMNS = ("ID", "Title", "Who", "State")
NOT_UNDER_KEY = f"{HEADING_PREFIX}unparented"
NOT_UNDER_TITLE = "not under a milestone"
REPEAT = "#"  # a repeated row's key is its qualified id, then `#n`
YOU = "you"
AGENT = "agent"
NO_ONE = "-"
STAR = "★"
_GATE = "⚑ "
_BRANCH = "  ├ "
_LAST_BRANCH = "  └ "
_FOLDED = "▸ "
_OPEN = "▾ "
_CLOSED = frozenset({State.done, State.cancelled})
# Set aside: closed, or parked off the critical path; neither is anyone's to act on now.
_ASIDE = _CLOSED | {State.parked}
_CLOSED_STATUS = frozenset({Status.done, Status.cancelled})
_STUCK = frozenset({State.blocked, State.stuck, State.held})
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


class TreeFilter(StrEnum):
    """What the project tab shows, under `v`."""

    remaining = "remaining"
    all = "all"
    yours = "yours"
    agents = "agents"
    blocked = "blocked"


@dataclasses.dataclass(frozen=True)
class Palette:
    """The styles the tree's Who and State words take; the app's come from its theme."""

    owner: str = "bold magenta"
    agent: str = "cyan"
    blocked: str = "red"
    held: str = "yellow"
    done: str = "dim"
    heading: str = "bold"


DEFAULT_PALETTE = Palette()

# Each Palette field and the theme variable it takes its colour from.
_THEME_NAMES = {
    "owner": "text-accent",
    "agent": "text-primary",
    "blocked": "text-error",
    "held": "text-secondary",
    "done": "text-success",
}


def palette_from(variables: Mapping[str, str]) -> Palette:
    """Return the palette of a theme: each colour from its variable, else the default's.

    Args:
        variables: The theme's variables, such as Textual's `App.theme_variables`.

    Returns:
        The palette; a variable that is missing or no `#rrggbb` colour keeps the default.
    """
    owner = _colour(variables, "owner", DEFAULT_PALETTE.owner)
    return Palette(
        owner=f"bold {owner}" if owner != DEFAULT_PALETTE.owner else owner,
        agent=_colour(variables, "agent", DEFAULT_PALETTE.agent),
        blocked=_colour(variables, "blocked", DEFAULT_PALETTE.blocked),
        held=_colour(variables, "held", DEFAULT_PALETTE.held),
        done=_colour(variables, "done", DEFAULT_PALETTE.done),
    )


def _colour(variables: Mapping[str, str], field: str, default: str) -> str:
    """Return the colour the theme gives Palette field `field`, or `default`."""
    value = variables.get(_THEME_NAMES[field], "")
    return value if _HEX.fullmatch(value) else default


@dataclasses.dataclass(frozen=True)
class ProjectRows:
    """The tree's rows for one filter and set of folds, and how many rows the filter shows.

    `shown` counts the milestones and tasks the filter shows, folded or not; `total` counts every
    one; neither counts the heading. `yours` says, row by row, whether the row is an open task of
    the owner's, which `]` and `[` move to. `parents` maps each row under a milestone, and the
    milestone's own, to the milestone's id, for folding.
    """

    rows: list[Row]
    shown: int
    total: int
    yours: list[bool] = dataclasses.field(default_factory=list)
    parents: dict[str, str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Located:
    """Where the cursor goes for a row asked for, the folds that show it, and any note to show."""

    folded: frozenset[str]
    cursor: str | None  # None leaves the cursor where it is
    note: str | None


class _Item(NamedTuple):
    """A task's row in the tree: its key, its row, and whether it gates its milestone."""

    key: str
    row: TreeRow
    gate: bool


class _Group(NamedTuple):
    """A milestone and its tasks; with no milestone, the tasks under none."""

    key: str
    milestone: MilestoneNode | None
    items: list[_Item]


class _Keys:
    """Hands out row keys: the qualified id, then `#n` for the n-th time an id is met."""

    def __init__(self, project: str) -> None:
        """Key the rows of `project`."""
        self.project = project
        self.seen: dict[str, int] = {}

    def key(self, task_id: str) -> str:
        """Return the next key for `task_id`.

        Args:
            task_id: The task's id in the project.

        Returns:
            `project:ID`, then `project:ID#2` and on for the same id again.
        """
        count = self.seen.get(task_id, 0) + 1
        self.seen[task_id] = count
        qualified = f"{self.project}:{task_id}"
        return qualified if count == 1 else f"{qualified}{REPEAT}{count}"


def _groups(project: str, tree: Tree) -> list[_Group]:
    """Return each milestone with its children then gates, then the tasks under no milestone."""
    keys = _Keys(project)
    groups: list[_Group] = []
    for node in tree.milestones:
        key = keys.key(node.id)
        items = [_Item(keys.key(row.id), row, gate=False) for row in node.children]
        items += [_Item(keys.key(row.id), row, gate=True) for row in node.gates]
        groups.append(_Group(key, node, items))
    loose = [_Item(keys.key(row.id), row, gate=False) for row in tree.unparented]
    groups.append(_Group(NOT_UNDER_KEY, None, loose))
    return groups


def shows(row: TreeRow, show: TreeFilter) -> bool:
    """Return whether filter `show` shows task row `row`.

    Args:
        row: The task's row of the tree.
        show: The filter.

    Returns:
        True when the task's row shows.
    """
    if show is TreeFilter.all:
        return True
    if row.state in _ASIDE:
        # A parked task is still to do some day, so it remains; nobody's to act on now.
        return show is TreeFilter.remaining and row.state is State.parked
    if show is TreeFilter.remaining:
        return True
    if show is TreeFilter.yours:
        return row.owner == Owner.human
    if show is TreeFilter.agents:
        return row.owner != Owner.human
    return row.state in _STUCK


def _milestone_kept(node: MilestoneNode, show: TreeFilter, items: list[_Item]) -> bool:
    """Return whether a milestone's row shows: a task under it does, or it is left or all shows."""
    if items or show is TreeFilter.all:
        return True
    return show is TreeFilter.remaining and node.status not in _CLOSED_STATUS


def _percent(node: MilestoneNode) -> str:
    """Return a milestone's floored percent done, `-` with no tasks counted."""
    progress = node.progress
    if not progress.total:
        return NO_ONE
    return f"{progress.done * 100 // progress.total}%"


def _milestone_row(group: _Group, node: MilestoneNode, hidden: int | None, palette: Palette) -> Row:
    """Return a milestone's row; `hidden` is the count folded under it, None when it is open."""
    title = f"{node.title} {STAR}" if node.focus else node.title
    if hidden is not None:
        title = f"{title} ({hidden})"
    style = palette.done if node.status in _CLOSED_STATUS else ""
    glyph = _OPEN if hidden is None else _FOLDED
    state = Text(_percent(node), style=style)
    cells = (Text(f"{glyph}{node.id}"), Text(title), Text(NO_ONE), state)
    return Row(group.key, cells)


def _state_word(row: TreeRow) -> str:
    """Return a task's State cell: its state word, or `held: PROJECT:ID` for a held one."""
    state = row.state
    if state is State.held:
        return f"held: {', '.join(row.waits_on)}"
    if state is State.human:
        return "doing" if row.status == Status.doing else "ready"
    return str(state).replace("_", " ")


def _state_style(state: State, palette: Palette) -> str:
    """Return the style of a task's State word: blocked, held, done or parked, or none."""
    if state in {State.blocked, State.stuck}:
        return palette.blocked
    if state is State.held:
        return palette.held
    return palette.done if state in _ASIDE else ""


def _task_row(item: _Item, indent: str, palette: Palette) -> Row:
    """Return a task's row, indented under its milestone, a gate marked."""
    row = item.row
    mine = row.owner == Owner.human
    who = Text(YOU if mine else AGENT, style=palette.owner if mine else palette.agent)
    state = Text(_state_word(row), style=_state_style(row.state, palette))
    marker = _GATE if item.gate else ""
    cells = (Text(f"{indent}{marker}{row.id}"), Text(row.title), who, state)
    return Row(item.key, cells)


@dataclasses.dataclass
class _Laying:
    """One filter and set of folds, the rows laid out so far, and how many the filter shows."""

    show: TreeFilter
    folded: frozenset[str]
    palette: Palette
    rows: list[Row] = dataclasses.field(default_factory=list)
    yours: list[bool] = dataclasses.field(default_factory=list)
    shown: int = 0
    parents: dict[str, str] = dataclasses.field(default_factory=dict)

    def add(self, row: Row, *, yours: bool = False) -> None:
        """Add `row`, an open task of the owner's when `yours`.

        Args:
            row: The row to add.
            yours: Whether `]` and `[` stop on it.
        """
        self.rows.append(row)
        self.yours.append(yours)

    def add_tasks(self, items: list[_Item], *, branched: bool) -> None:
        """Add a row per task in `items`, hung from a milestone's branch when `branched`.

        Args:
            items: The tasks.
            branched: Whether the tasks sit under a milestone: `├` before each id, `└` the last.
        """
        last = len(items) - 1
        for at, item in enumerate(items):
            indent = _branch(at=at, last=last) if branched else ""
            self.add(_task_row(item, indent, self.palette), yours=is_yours(item.row))


def _branch(*, at: int, last: int) -> str:
    """Return the tree line before the id of the task at `at`: `└` for the last, `├` before."""
    return _LAST_BRANCH if at == last else _BRANCH


def is_yours(row: TreeRow) -> bool:
    """Return whether task row `row` is open and the owner's: where `]` and `[` stop.

    Args:
        row: The task's row of the tree.

    Returns:
        True for an open, unparked task whose owner is the human.
    """
    return row.owner == Owner.human and row.state not in _ASIDE


def _lay_group(group: _Group, laying: _Laying) -> None:
    """Add one group's rows to `laying`: a milestone, folded or over its tasks; or the loose."""
    items = [item for item in group.items if shows(item.row, laying.show)]
    node = group.milestone
    if node is None:
        _lay_loose(items, laying)
        return
    if not _milestone_kept(node, laying.show, items):
        return
    hidden = len(items) if node.id in laying.folded else None
    laying.add(_milestone_row(group, node, hidden, laying.palette))
    laying.parents[group.key] = node.id
    laying.shown += 1 + len(items)
    if hidden is None:
        laying.add_tasks(items, branched=True)
        laying.parents.update(dict.fromkeys([item.key for item in items], node.id))


def _lay_loose(items: list[_Item], laying: _Laying) -> None:
    """Add the tasks under no milestone that show to `laying`, under their heading."""
    if not items:
        return
    heading = Text(NOT_UNDER_TITLE, style=laying.palette.heading)
    laying.add(Row(NOT_UNDER_KEY, (Text(""), heading, Text(""), Text(""))))
    laying.add_tasks(items, branched=False)
    laying.shown += len(items)


def project_rows(
    project: str,
    tree: Tree,
    show: TreeFilter,
    folded: frozenset[str],
    palette: Palette = DEFAULT_PALETTE,
) -> ProjectRows:
    """Return the tree's rows that filter `show` shows, with the milestones in `folded` folded.

    Args:
        project: The project's name, which qualifies each row key.
        tree: The project's tree, done work included.
        show: The filter.
        folded: The ids of the milestones folded.
        palette: The styles of the Who and State words.

    Returns:
        The rows, how many milestones and tasks the filter shows, and how many there are.
    """
    laying = _Laying(show, folded, palette)
    everything = _Laying(TreeFilter.all, frozenset(), palette)
    for group in _groups(project, tree):
        _lay_group(group, laying)
        _lay_group(group, everything)
    return ProjectRows(laying.rows, laying.shown, everything.shown, laying.yours, laying.parents)


def default_folded(tree: Tree) -> frozenset[str]:
    """Return the milestones a project opens with folded: all but the focused and the owner's.

    Args:
        tree: The project's tree.

    Returns:
        The id of every milestone that is not focused and has no open task of the owner's.
    """
    folded: set[str] = set()
    for node in tree.milestones:
        rows = [*node.children, *node.gates]
        mine = [row for row in rows if is_yours(row)]
        if not (node.focus or mine):
            folded.add(node.id)
    return frozenset(folded)


def locate(project: str, tree: Tree, show: TreeFilter, folded: frozenset[str], key: str) -> Located:
    """Return where the cursor goes for row `key`, unfolding the milestone that hides it.

    When the filter hides the row, the filter is kept, and the note says so: the cursor goes to
    the row's milestone when that shows, else to the first row shown, else stays where it is.

    Args:
        project: The project's name.
        tree: The project's tree, done work included.
        show: The filter.
        folded: The ids of the milestones folded now.
        key: The qualified id asked for, a task's or a milestone's.

    Returns:
        The folds, the row key to land on (None to leave the cursor), and the note, if any.
    """
    target = _target(_groups(project, tree), key)
    if target is None:
        return Located(folded, key, None)
    if target.item is not None and shows(target.item.row, show):
        node = target.group.milestone
        opened = folded - {node.id} if node is not None else folded
        return Located(opened, key, None)
    laid = project_rows(project, tree, show, folded)
    shown = [row.key for row in laid.rows if not row.key.startswith(HEADING_PREFIX)]
    if key in shown:
        return Located(folded, key, None)
    cursor = target.group.key if target.group.key in shown else next(iter(shown), None)
    note = f'{target.id} is hidden by "{show}" · v a shows it'
    return Located(folded, cursor, note)


class _Target(NamedTuple):
    """A row asked for: its group, its task (None for the milestone's own row), and its id."""

    group: _Group
    item: _Item | None
    id: str


def _target(groups: list[_Group], key: str) -> _Target | None:
    """Return the milestone or task row keyed `key`, or None when the tree has none."""
    for group in groups:
        node = group.milestone
        if node is not None and group.key == key:
            return _Target(group, None, node.id)
        for item in group.items:
            if item.key == key:
                return _Target(group, item, item.row.id)
    return None


def showing_line(show: TreeFilter, laid: ProjectRows) -> str:
    """Return the title line's part that names the filter and counts the rows.

    Args:
        show: The filter.
        laid: The rows it shows.

    Returns:
        Such as `showing: remaining · 13 of 31`.
    """
    return f"showing: {show} · {laid.shown} of {laid.total}"


_EMPTY = {
    TreeFilter.remaining: "nothing left in {project}",
    TreeFilter.all: "nothing in {project} yet",
    TreeFilter.yours: "nothing of yours in {project}",
    TreeFilter.agents: "nothing for agents in {project}",
    TreeFilter.blocked: "nothing blocked, stuck or held in {project}",
}


def empty_line(project: str, show: TreeFilter) -> str:
    """Return what the detail pane says when filter `show` shows no row of `project`.

    Args:
        project: The project's name.
        show: The filter.

    Returns:
        Such as `nothing of yours in api`.
    """
    return _EMPTY[show].format(project=project)


def row_task(key: str | None) -> str | None:
    """Return the qualified id a row key names: a repeat's `#n` dropped, a heading none.

    Args:
        key: The row key under the cursor, or None for an empty table.

    Returns:
        The qualified id, or None for a heading or no row.
    """
    if key is None or key.startswith(HEADING_PREFIX):
        return None
    return key.partition(REPEAT)[0]
