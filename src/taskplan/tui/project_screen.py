"""Tab 3, one project: its tree as one foldable table with a filter, beside the detail pane.

The flow: `TpApp.go` fills the tab through `show_project(name, cursor)`. Leaving a project
(`leave`) keeps its folds and cursor in `memory` as a `ProjectPlace`; showing it again restores
them, and a project shown for the first time opens with `project_rows.default_folded`. A `cursor`
from Enter on another tab waits in `landing` for the next read, which `locate`s it: the milestone
over it unfolds, or, when the filter hides it, the cursor lands on its milestone and a note says so
(`holder.say`). `read_rows` reads the project (`project_view`) into `view`; `lay_rows` lays its
tree out for the tab's filter `show` and the project's `folded` (`project_rows.project_rows`) into
the table, and the title line says the filter and the count. ← and → (`fold`, `unfold`) and the
`v` menu (`set_show`) change the folds or the filter, then lay the rows out again (`redraw`)
without reading the project again. The filter belongs to the tab; the folds and cursor belong to
each project. While the find bar holds text, `lay_rows` lays the tree out with nothing folded, so
a task under a folded milestone can be found, and `find_parents` keeps each found task's milestone
(`ProjectRows.parents`) and each loose task's heading, and a row is found by its qualified id, its
key, as well as by its cells; the folds come back when the find is
cleared, and meanwhile ← and → change nothing and say so (`FOLD_WHILE_FINDING`). Showing another
project, or landing a cursor from another tab, drops the find (`forget_find`). `TreeTable` binds
← and → itself, since a table's own would scroll it sideways first, and Enter hidden, since no
project opens from this tab.
"""

from collections.abc import Mapping
from typing import ClassVar, NamedTuple

from textual.binding import BindingType
from textual.widget import Widget
from textual.widgets import Static

from .detail import no_task_text
from .detail_panel import DetailPanel
from .holder import SnapshotHolder
from .keymap import bindings_of, footer_bindings
from .keys import Tab
from .list_screen import FOLD_WHILE_FINDING, ListScreen
from .list_tables import TABLE_ACTIONS, HeadedTable
from .project_rows import (
    PROJECT_COLUMNS,
    ProjectRows,
    TreeFilter,
    default_folded,
    empty_line,
    locate,
    palette_from,
    project_rows,
    row_task,
    showing_line,
)
from .project_view import ProjectView, project_view
from .rows import Row, heading_of
from .yours import flagged, yours_flags

PROJECT_HINT = "Enter on a project opens it here"


class ProjectPlace(NamedTuple):
    """How a project was left: its folded milestones, and the row under the cursor."""

    folded: frozenset[str]
    cursor: str | None


class TreeTable(HeadedTable):
    """The project's tree: ← folds and → unfolds the milestone, where a table would scroll.

    Enter is bound here too, hidden: it opens no project on this tab, and says so.
    """

    BINDINGS: ClassVar[list[BindingType]] = bindings_of(
        (*TABLE_ACTIONS, "fold", "unfold"), {Tab.project}
    )


class ProjectScreen(ListScreen):
    """Tab 3: one project as one tree, folded and filtered, the project named on top."""

    tab: ClassVar[Tab] = Tab.project
    BINDINGS: ClassVar[list[BindingType]] = footer_bindings(Tab.project)
    COLUMNS: ClassVar[tuple[str, ...]] = PROJECT_COLUMNS
    SHOW_MENU: ClassVar[str | None] = "show-project"
    FIND_BY_KEY: ClassVar[bool] = True  # a row's key is its task's qualified id, `api:T-0001`

    def __init__(self, holder: SnapshotHolder) -> None:
        """Show no project yet, but the hint; `show_project` fills it from `holder.snapshot`."""
        table = TreeTable(id="project-tree", cursor_type="row")
        pane = DetailPanel("project-detail")
        super().__init__(holder, table, pane)
        self.project: str | None = None
        self.show = TreeFilter.remaining
        self.memory: dict[str, ProjectPlace] = {}
        self.folded: frozenset[str] | None = None  # None until the project's tree is read
        self.landing: str | None = None
        self.title_line = Static(id="project-title", markup=False)
        self.view = ProjectView(PROJECT_HINT, None)
        self.laid = ProjectRows([], 0, 0)

    def title_part(self) -> Widget:
        """Return the project's title line.

        Returns:
            The title line.
        """
        return self.title_line

    def show_project(self, name: str | None, cursor: str | None) -> None:
        """Show project `name`, with the cursor on row `cursor`, or as it was left in `name`.

        Args:
            name: The project to show, or None for none, which shows the hint.
            cursor: The qualified id to land on, unfolding or noting what hides it; None for the
                last place.
        """
        if name != self.project:
            self.leave()
            place = self.memory.get(name) if name is not None else None
            self.folded = place.folded if place is not None else None
            self.wanted = place.cursor if place is not None else None
        if name != self.project or cursor is not None:
            self.forget_find()
        self.landing = cursor
        self.project = name
        self.reload_if_shown()

    def leave(self) -> None:
        """Remember the folds and the cursor's row of the project shown, for its return."""
        if self.project is not None and self.folded is not None:
            self.memory[self.project] = ProjectPlace(self.folded, self.cursor_key())

    def subject(self) -> str | None:
        """Return the project shown.

        Returns:
            Its name, or None before one was opened.
        """
        return self.project

    def context(self) -> str:
        """Return the project, its percent and focus, and the filter, for the tab bar.

        Returns:
            Such as `api · 40% · focus M-0003 · remaining`; empty with no project.
        """
        if not self.view.context:
            return ""
        return f"{self.view.context} · {self.show}"

    def rows(self) -> list[Row]:
        """Return the tree's rows, as last laid out.

        Returns:
            The rows the filter shows, folded as the project is.
        """
        return self.laid.rows

    def yours(self) -> list[bool]:
        """Return whether each row is an open task of the owner's, for `]` and `[`.

        Returns:
            One flag per row in the table, as laid out and narrowed.
        """
        return yours_flags(self.row_keys(), flagged(self.laid.rows, self.laid.yours))

    def find_parents(self, rows: list[Row]) -> Mapping[str, str]:
        """Return what each row belongs under: a task its milestone, a loose task its heading.

        Args:
            rows: The tree's rows, as laid out.

        Returns:
            Each row key mapped to its milestone's row key, or to the heading above it.
        """
        parents = heading_of(rows)
        for key, milestone in self.laid.parents.items():
            parent = f"{self.project}:{milestone}"
            if key != parent:
                parents[key] = parent
        return parents

    def read_rows(self) -> None:
        """Read the project again, open it as left or first folded, land any cursor, lay it out."""
        if self.project is None:
            self.view = ProjectView(PROJECT_HINT, None)
        else:
            self.view = project_view(self.holder.snapshot, self.project)
        tree = self.view.tree
        if tree is not None and self.folded is None:
            self.folded = default_folded(tree)
        landing, self.landing = self.landing, None
        if landing is not None:
            self.land_on(landing)
        self.lay_rows()

    def land_on(self, key: str) -> None:
        """Aim the cursor at row `key`, unfolding its milestone, or say the filter hides it.

        Args:
            key: The qualified id asked for.
        """
        tree = self.view.tree
        if self.project is None or tree is None:
            return
        folded = self.folded or frozenset()
        located = locate(self.project, tree, self.show, folded, key)
        self.folded = located.folded
        if located.cursor is not None:
            self.wanted = located.cursor
        if located.note is not None:
            self.holder.say(located.note)

    def lay_rows(self) -> None:
        """Lay the tree out for the filter and folds, into the title line and the table."""
        tree = self.view.tree
        self.laid = ProjectRows([], 0, 0)
        title = self.view.title
        if self.project is not None and tree is not None:
            palette = palette_from(self.app.theme_variables)
            folded = frozenset() if self.find_text else self.folded or frozenset()
            self.laid = project_rows(self.project, tree, self.show, folded, palette)
            title = f"{title}  {showing_line(self.show, self.laid)}"
        self.title_line.update(title)
        self.fill_table()
        wanted, self.wanted = self.wanted, None
        if wanted is not None:
            self.land(self.list_table, wanted)

    def set_show(self, show: TreeFilter) -> None:
        """Show what filter `show` shows, in every project shown from now on.

        Args:
            show: The filter.
        """
        self.show = show
        self.redraw()

    def fold(self) -> None:
        """Fold the milestone the cursor is on or under, the cursor onto it; not while finding."""
        if self.find_text:
            self.holder.say(FOLD_WHILE_FINDING, "warning")
            return
        milestone = self.milestone_at_cursor()
        if milestone is None:
            return
        self.folded = (self.folded or frozenset()) | {milestone}
        self.wanted = f"{self.project}:{milestone}"
        self.redraw()

    def unfold(self) -> None:
        """Unfold the milestone the cursor is on; not while finding."""
        if self.find_text:
            self.holder.say(FOLD_WHILE_FINDING, "warning")
            return
        milestone = self.milestone_at_cursor()
        if milestone is None:
            return
        self.folded = (self.folded or frozenset()) - {milestone}
        self.redraw()

    def milestone_at_cursor(self) -> str | None:
        """Return the id of the milestone the cursor's row is, or is under.

        Returns:
            The milestone's id, or None for a row under none, or no row.
        """
        key = self.cursor_key()
        return self.laid.parents.get(key) if key is not None else None

    def task_of(self, key: str | None) -> str | None:
        """Return the qualified id of row `key`, without the `#n` a repeated row carries.

        Args:
            key: A row key, or None for an empty table.

        Returns:
            The qualified id, or None.
        """
        return row_task(key)

    def detail_text(self, key: str | None) -> str:
        """Return why the project cannot be read, what the filter left out, or a reload hint.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The text for the detail panel, for a row that names no task; empty with no project.
        """
        if self.project is None:
            return ""
        if self.view.problem:
            return self.view.problem
        if key is None:
            return empty_line(self.project, self.show)
        return no_task_text(row_task(key))

    def refusal(self, key: str | None) -> str | None:
        """Return the hint with no project, or that it cannot be read; a task row needs no reason.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The sentence to show, or None.
        """
        del key
        if self.project is None:
            return PROJECT_HINT
        return f"{self.project} cannot be read; r reloads" if self.view.problem else None
