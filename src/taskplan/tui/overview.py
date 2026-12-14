"""The overview's rows, with no Textual: one heading per group, then its projects.

`overview_rows` makes an `overview_groups.Member` per project (`_project_entry` for a readable one, from
`progress.project_progress` and `counts.holder_counts` so the figures equal
`tp status --all-projects`, its name marked with where it stands (`standing.standing_of`);
`_broken_entry` for one that could not be read; `_untracked_entry`, only
under `all`), keeps those the `ProjectsShow` lists, and lays them out: under `Order.group` by
registry group in name order with the ungrouped last, each under its heading with the group's
roll-up, a folded group showing only its heading (`overview_groups.group_rows`); under any other
order flat, in the order `sorting.sort_names` gives, the unreadable last. Untracked
projects (no `.plan/`) get no row unless shown; `untracked_line` names them.
`project_title` is the Project screen's title line, from the same percent and focus helpers;
`focused_milestone` is the milestone its Focus cell names, which `U` opens Unlock on.

`project_detail` is the detail pane for the row under the cursor (`_readable_detail` for a project,
`_broken_detail` for one that could not be read), and `refusal` is what an action key says on this
screen, which holds no tasks to act on.

`waiting_line` words what waits on the owner across the projects for the line above the table.

On the tabs whose headings are never selected (Mine, a project's tree): `selectable_row` finds the
next row that is not a heading, up or down, which the up and down keys move to; `settled_row` is
where the cursor rests after a refill, and `nearest_selectable` where it goes when it lands on a
heading any other way. On Projects a heading holds the cursor, to fold its group.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from rich.text import Text

from taskplan.counts import holder_counts
from taskplan.progress import Focus, Progress, project_progress
from taskplan.projects import split_qualified
from taskplan.render.summary import owner_part

from .data import ProjectSnapshot, Snapshot, broken, untracked
from .overview_groups import NO_GROUP, Member, group_rows
from .rows import CLOSED_PREFIX, HEADING, Row
from .sorting import DEFAULT_SORT, Figures, Order, ProjectsShow, Sort, sort_names
from .standing import DEFAULT_STANDING_PALETTE, StandingPalette, marked, standing_of
from .sync_marks import SYNC_COLUMN

# The counts and the sync markers before the focus, so the focus title is the column a narrow
# screen cuts. The Sync cell stays empty here: the screen fills it from the last `S`.
OVERVIEW_COLUMNS = (
    "Project",
    "Done",
    "Miles",
    "You",
    "Agents",
    "Blocked",
    "Held",
    SYNC_COLUMN,
    "Focus",
)
SYNC_CELL = OVERVIEW_COLUMNS.index(SYNC_COLUMN)
HEADING_PREFIX = HEADING  # one heading mark for every table
UNTRACKED_PREFIX = "?"
NOTHING_WAITS = "Nothing waits on you"
SELECT_ROW = "select a project or a task"
FOLD_GROUP = "← folds the group and → unfolds it; select a project to open it"
OPEN_PROJECT = "open the project (Enter) to act on its tasks"
NOTHING_TRACKED = "No registered project has a plan yet."
NOTHING_YOURS = "No project here waits on you. v a shows every project."
NOTHING_YOURS_HERE = "Nothing here waits on you"
_NONE = "-"
_WIDTH = len(OVERVIEW_COLUMNS)


def _percent(percent: int | None) -> str:
    """Return a percent as text, `-` when there is none."""
    return _NONE if percent is None else f"{percent}%"


def _milestones(progress: Progress) -> str:
    """Return `3/7`, milestones done out of those not cancelled; `-` when there are none."""
    count = progress.milestones
    return f"{count.done}/{count.total}" if count.total else _NONE


def _focus_name(project: ProjectSnapshot, focus: Focus) -> str:
    """Return the first focused milestone's id and title: `M-0007 Stage 4b`."""
    first = focus.milestones[0]
    found = project.tasks.get(first)
    return f"{first} {found.title}" if found is not None else first


def _focus(project: ProjectSnapshot, progress: Progress) -> str:
    """Return the first focused milestone, its title and the focus percent, `+N` for N more."""
    focus = progress.focus
    if focus is None:
        return _NONE
    more = len(focus.milestones) - 1
    extra = f" +{more}" if more else ""
    return f"{_focus_name(project, focus)} {_percent(focus.percent)}{extra}"


def focused_milestone(project: ProjectSnapshot) -> str | None:
    """Return the project's first focused milestone, by id: the one its Focus cell names.

    Args:
        project: The readable project.

    Returns:
        The milestone's id, or None when no milestone is focused.
    """
    focus = project_progress(project.tasks).focus
    return focus.milestones[0] if focus is not None else None


def project_title(project: ProjectSnapshot) -> str:
    """Return the Project screen's title line, from the same figures as the project's row.

    Args:
        project: The readable project.

    Returns:
        `api  66% · 5 of 7 milestones · focus M-0007 Stage 4b`; no focus part without a focus.
    """
    progress = project_progress(project.tasks)
    count = progress.milestones
    parts = [_percent(progress.percent), f"{count.done} of {count.total} milestones"]
    if progress.focus is not None:
        parts.append(f"focus {_focus_name(project, progress.focus)}")
    return f"{project.name}  {' · '.join(parts)}"


def project_context(project: ProjectSnapshot) -> str:
    """Return the tab bar's context for the project tab: the project, its percent, its focus.

    Args:
        project: The readable project.

    Returns:
        `api · 66% · focus M-0007`; no focus part without a focus.
    """
    progress = project_progress(project.tasks)
    parts = [project.name, _percent(progress.percent)]
    if progress.focus is not None:
        parts.append(f"focus {progress.focus.milestones[0]}")
    return " · ".join(parts)


def _project_entry(project: ProjectSnapshot, palette: StandingPalette) -> Member:
    """Return a readable project's entry; its row's cells are the figures of `tp status`.

    Its name carries the glyph of where it stands, and its name and Done cells that state's style.
    """
    progress = project_progress(project.tasks)
    counts = holder_counts(project.tasks, project.held)
    blocked = counts.blocked_or_stuck + counts.held
    figures = Figures(project.name, progress.percent, counts.yours, counts.agents, blocked)
    standing = standing_of(figures, progress)
    cells = (
        marked(project.name, standing, palette),
        Text(_percent(progress.percent), style=palette.style(standing)),
        _milestones(progress),
        str(counts.yours),
        str(counts.agents),
        str(counts.blocked_or_stuck),
        str(counts.held),
        "",
        _focus(project, progress),
    )
    row = Row(project.name, cells)
    return Member(project.group or "", row, figures, progress, standing)


def _broken_entry(name: str, group: str | None) -> Member:
    """Return the entry of a project that could not be read."""
    cells = (name, "broken", *([""] * (_WIDTH - 2)))
    row = Row(f"{CLOSED_PREFIX}{name}", cells)
    return Member(group or "", row, Figures(name, None, 0, 0, 0), None)


def _untracked_entry(name: str, group: str | None) -> Member:
    """Return the dimmed entry of a project with no plan, shown under `all`."""
    cells = (name, "no plan", *([""] * (_WIDTH - 2)))
    dimmed = tuple(Text(cell, style="dim") for cell in cells)
    row = Row(f"{UNTRACKED_PREFIX}{name}", dimmed)
    return Member(group or "", row, Figures(name, None, 0, 0, 0), None)


def listed_projects(snapshot: Snapshot, show: ProjectsShow) -> list[ProjectSnapshot]:
    """Return the readable projects the Projects tab lists under `show`.

    Args:
        snapshot: The loaded projects.
        show: `yours` keeps those with work waiting on the owner; any other show keeps every one.

    Returns:
        The projects, in the snapshot's order.
    """
    projects = list(snapshot.projects.values())
    if show is not ProjectsShow.yours:
        return projects
    return [project for project in projects if holder_counts(project.tasks, project.held).yours]


def _readable_entries(
    snapshot: Snapshot, show: ProjectsShow, palette: StandingPalette
) -> list[Member]:
    """Return the entries of the readable projects `show` lists."""
    return [_project_entry(project, palette) for project in listed_projects(snapshot, show)]


def _other_entries(snapshot: Snapshot, show: ProjectsShow) -> list[Member]:
    """Return the entries of projects that are not readable: broken ones under every show."""
    entries = [_broken_entry(closed.name, closed.group) for closed in broken(snapshot)]
    if show is ProjectsShow.all:
        gone = {closed.name: closed.group for closed in snapshot.closed}
        entries += [_untracked_entry(name, gone[name]) for name in untracked(snapshot)]
    return entries


def _by_figures_name(entry: Member) -> str:
    """Return an entry's project name, the key members of a group are put in order by."""
    return entry.figures.name


def _flat_rows(readable: list[Member], others: list[Member], sort: Sort) -> list[Row]:
    """Return the readable projects in `sort`'s order, then the unreadable ones by name."""
    by_name = {entry.figures.name: entry.row for entry in readable}
    names = sort_names([entry.figures for entry in readable], sort)
    tail = sorted(others, key=_by_figures_name)
    return [*(by_name[name] for name in names), *(entry.row for entry in tail)]


def overview_rows(
    snapshot: Snapshot,
    sort: Sort = DEFAULT_SORT,
    show: ProjectsShow = ProjectsShow.tracked,
    folded: frozenset[str] = frozenset(),
    palette: StandingPalette = DEFAULT_STANDING_PALETTE,
) -> list[Row]:
    """Return the Projects tab's rows, in `sort`'s order, for the projects `show` lists.

    Args:
        snapshot: The loaded projects.
        sort: The order and direction.
        show: `tracked` lists the projects with a plan and the broken ones; `yours` only those with
            work waiting on you (broken projects stay rows under every show); `all` adds the
            untracked ones as dimmed rows.
        folded: The groups folded now, under `Order.group`; "" is the ungrouped.
        palette: The style of each state a project can stand in.

    Returns:
        Under `Order.group`, each group's heading (keyed `#<group>`, the ungrouped last as
        `(no group)`) with its roll-up, in its worst project's style, then, unless folded, its
        projects by name, indented; under any other order, no headings. A readable project is
        keyed by name, its name marked with where it stands; a broken one `!<name>`, an
        untracked one `?<name>`.
    """
    readable = _readable_entries(snapshot, show, palette)
    others = _other_entries(snapshot, show)
    if sort.order is not Order.group:
        return _flat_rows(readable, others, sort)
    return group_rows([*readable, *others], sort, folded, palette)


def untracked_line(snapshot: Snapshot, show: ProjectsShow = ProjectsShow.tracked) -> str:
    """Return the names of the projects with no `.plan/`, or "" when there are none.

    Args:
        snapshot: The loaded projects.
        show: What the tab lists; under `all` the untracked have rows of their own.

    Returns:
        `10 untracked: a, b, ...`, or an empty string.
    """
    names = untracked(snapshot)
    if not names or show is ProjectsShow.all:
        return ""
    return f"{len(names)} untracked: {', '.join(names)}"


def _readable_detail(project: ProjectSnapshot) -> str:
    """Return a readable project's root, group, focus, what is the owner's, and its CLI commands."""
    progress = project_progress(project.tasks)
    yours = holder_counts(project.tasks, project.held).yours
    owner = owner_part(yours=yours, behind=progress.behind_owner, left=progress.left)
    lines = [
        project.name,
        "",
        f"Root: {project.root}",
        f"Group: {project.group or NO_GROUP}",
        f"Focus: {_focus(project, progress)}",
        owner or NOTHING_YOURS_HERE,
        "",
        f"$ tp --project {project.name} status",
        f"$ tp --project {project.name} tree",
    ]
    return "\n".join(lines)


def _broken_detail(snapshot: Snapshot, name: str) -> str:
    """Return why project `name` could not be read."""
    for closed in broken(snapshot):
        if closed.name == name:
            return f"{name} cannot be read\n\n{closed.code}: {closed.message}\n\nr reloads"
    return f"{name} cannot be read; r reloads"


def _no_plan(key: str) -> str:
    """Return what is said of an untracked project's row `key`."""
    name = key.removeprefix(UNTRACKED_PREFIX)
    return f"{name} has no plan yet; tp init in its root starts one"


def project_detail(
    snapshot: Snapshot, key: str | None, show: ProjectsShow = ProjectsShow.tracked
) -> str:
    """Return the detail pane's text for the overview row `key`.

    Args:
        snapshot: The loaded projects.
        key: The row key under the cursor, or None for an empty table.
        show: Which projects the table lists, for what an empty one says.

    Returns:
        A project's root, group, focus and CLI equivalents; why a broken one cannot be read; a
        group's name for a heading; for an empty table, that no project waits on the owner
        under `v o`, else that nothing is tracked.
    """
    if key is None:
        return NOTHING_YOURS if show is ProjectsShow.yours else NOTHING_TRACKED
    if key.startswith(HEADING_PREFIX):
        return key.removeprefix(HEADING_PREFIX) or NO_GROUP
    if key.startswith(CLOSED_PREFIX):
        return _broken_detail(snapshot, key.removeprefix(CLOSED_PREFIX))
    if key.startswith(UNTRACKED_PREFIX):
        return _no_plan(key)
    project = snapshot.projects.get(key)
    if project is None:
        return f"{key} is no longer loaded; r reloads"
    return _readable_detail(project)


def refusal(key: str | None) -> str:
    """Return what an action key says on the overview, which has no task to act on.

    Args:
        key: The row key under the cursor, or None for an empty table.

    Returns:
        `SELECT_ROW` on an empty table, `FOLD_GROUP` on a heading, that the project cannot be
        read on a broken row, that it has no plan on an untracked one, else `OPEN_PROJECT`.
    """
    if key is None:
        return SELECT_ROW
    if key.startswith(HEADING_PREFIX):
        return FOLD_GROUP
    if key.startswith(CLOSED_PREFIX):
        return f"{key.removeprefix(CLOSED_PREFIX)} cannot be read; r reloads"
    if key.startswith(UNTRACKED_PREFIX):
        return _no_plan(key)
    return OPEN_PROJECT


def selectable_row(keys: Sequence[str], start: int, step: int) -> int | None:
    """Return the first row from `start`, moving by `step`, that is not a group heading.

    Args:
        keys: The table's row keys, in display order.
        start: The row to look at first.
        step: 1 to look down the table, -1 to look up.

    Returns:
        The row's index, or None when every row that way is a heading or there are none.
    """
    row = start
    while 0 <= row < len(keys):
        if not keys[row].startswith(HEADING_PREFIX):
            return row
        row += step
    return None


def settled_row(keys: Sequence[str], kept: str | None) -> int | None:
    """Return where the cursor rests after the rows are re-read.

    Args:
        keys: The table's row keys, in display order.
        kept: The key the cursor was on before, or None.

    Returns:
        The kept row while it is still there and not a heading, else the first project row;
        None when no row is a project.
    """
    if kept is not None and kept in keys and not kept.startswith(HEADING_PREFIX):
        return keys.index(kept)
    return selectable_row(keys, 0, 1)


def nearest_selectable(keys: Sequence[str], row: int) -> int | None:
    """Return the project row nearest `row`: itself, else the next below, else the next above.

    Args:
        keys: The table's row keys, in display order.
        row: The row the cursor landed on.

    Returns:
        The row's index, or None when no row is a project.
    """
    below = selectable_row(keys, row, 1)
    return below if below is not None else selectable_row(keys, row, -1)


@dataclass(frozen=True)
class WaitingLine:
    """The line above the Projects table: what waits on the owner, and the task to go to."""

    text: str
    target: str | None  # the qualified id of the task that frees the most


def waiting_line(snapshot: Snapshot) -> WaitingLine:
    """Return what waits on the owner across the projects, and the task that frees the most.

    Args:
        snapshot: The loaded projects.

    Returns:
        `▶ Waiting on you: N across P projects · frees the most: PROJECT:ID Title → K`, aimed at
        the first of the merged queue's "now" items; `Nothing waits on you` with no target.
    """
    now = snapshot.queue.now
    if not now:
        return WaitingLine(NOTHING_WAITS, None)
    top = now[0]
    projects = {split_qualified(item.id).project for item in now}
    noun = "project" if len(projects) == 1 else "projects"
    text = (
        f"▶ Waiting on you: {len(now)} across {len(projects)} {noun}"
        f" · frees the most: {top.id} {top.title} → {top.frees}"
    )
    return WaitingLine(text, top.id)
