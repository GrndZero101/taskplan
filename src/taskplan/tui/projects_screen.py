"""Tab 1 of `tp ui`, Projects: every project's progress and counts, grouped under headings.

`ProjectsScreen` keeps a `Sort` and a `ProjectsShow` for as long as the app runs (`set_sort`,
`set_show`; the keys are `,` and `v`), reads its rows from `overview_rows` with them and the
theme's colour for each state a project can stand in (`standing.palette_from`), and says both in
the tab bar (`context`). Its rows sit under headings in a `HeadedTable`. At the top sits the
summary strip (`summary_strip.summary_line`), how far the listed projects have got together; under it
the waiting line (`WaitingBar`, focusable): Enter on it, or `w`, goes to Mine on the task it names
(`waiting_target`). A project row's summary shows as text (`panel_view`), never a task; `]` and
`[` stop on a project with something in "Yours now".
"""

from typing import ClassVar

from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import Static

from .detail_panel import DetailPanel
from .detail_view import PanelView
from .holder import SnapshotHolder
from .keymap import bindings_of, footer_bindings
from .keys import Tab
from .list_screen import FOLD_WHILE_FINDING, ListScreen
from .list_tables import TABLE_ACTIONS, ListTable
from .overview import (
    OVERVIEW_COLUMNS,
    SYNC_CELL,
    overview_rows,
    project_detail,
    refusal,
    untracked_line,
    waiting_line,
)
from .overview_groups import group_above, heading_key, resting_row
from .rows import Row
from .sorting import Order, ProjectsShow, Sort, pick, show_label, sort_label
from .standing import palette_from as standing_palette
from .summary_strip import summary_line
from .sync_marks import palette_from as sync_palette
from .sync_marks import sync_line, with_sync
from .yours import yours_flags

SYNC_ACTION = "S sync"  # the action row: one chip, which runs what `S` does


class WaitingBar(Static, can_focus=True):
    """The line above the Projects table; Enter on it goes to Mine on the task it names."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("enter", "app.waiting", "Go", show=False)]


class GroupTable(ListTable):
    """The projects under their group headings: the cursor rests on a heading too, to fold it.

    ← folds and → unfolds the group, where a table would scroll.
    """

    BINDINGS: ClassVar[list[BindingType]] = bindings_of(
        (*TABLE_ACTIONS, "fold", "unfold"), {Tab.projects}
    )


class ProjectsScreen(ListScreen):
    """Tab 1: every project's progress and counts, grouped, with the untracked ones on one line."""

    tab: ClassVar[Tab] = Tab.projects
    BINDINGS: ClassVar[list[BindingType]] = footer_bindings(Tab.projects)
    COLUMNS: ClassVar[tuple[str, ...]] = OVERVIEW_COLUMNS

    SHOW_MENU: ClassVar[str | None] = "show-projects"
    AUTO_FOCUS: ClassVar[str | None] = "#projects"  # not the waiting line above the table

    list_table: GroupTable

    def __init__(self, holder: SnapshotHolder) -> None:
        """Show the projects of `holder.snapshot`."""
        table = GroupTable(id="projects", cursor_type="row")
        pane = DetailPanel("projects-detail")
        super().__init__(holder, table, pane)
        self.summary = Static(id="summary", markup=False)
        self.untracked = Static(id="untracked", markup=False)
        self.waiting = WaitingBar(id="waiting", markup=False)
        self.sort = Sort()
        self.show = ProjectsShow.tracked
        self.folded: frozenset[str] = frozenset()

    def list_part(self) -> Widget:
        """Return the summary strip and the waiting line over the table, the untracked line under it.

        Returns:
            The column holding all four.
        """
        parts = (self.summary, self.waiting, self.list_table, self.untracked)
        return Vertical(*parts, classes="list")

    def context(self) -> str:
        """Return the sort and the filter in use, for the tab bar.

        Returns:
            Both in words, such as `by name ↓ · yours`.
        """
        return f"{sort_label(self.sort)} · {show_label(self.show)}"

    def set_sort(self, order: Order) -> None:
        """Sort by `order`, or reverse the sort when it already is by that order.

        Args:
            order: The order a sort key named.
        """
        self.sort = pick(self.sort, order)
        self.reload_rows()

    def set_show(self, show: ProjectsShow) -> None:
        """List the projects `show` names.

        Args:
            show: The filter a show key named.
        """
        self.show = show
        self.reload_rows()

    def waiting_target(self) -> str | None:
        """Return the task the waiting line names.

        Returns:
            Its qualified id, or None when nothing waits on the owner.
        """
        return waiting_line(self.holder.snapshot).target

    def rows(self) -> list[Row]:
        """Return a heading per group, then its projects unless it is folded; none while finding.

        Returns:
            The overview's rows.
        """
        folded = frozenset() if self.find_text else self.folded
        variables = self.app.theme_variables
        palette = standing_palette(variables)
        rows = overview_rows(self.holder.snapshot, self.sort, self.show, folded, palette)
        return with_sync(rows, self.holder.synced, SYNC_CELL, sync_palette(variables))

    def read_rows(self) -> None:
        """Re-read the rows, the strip and the lines; the cursor stays on its row, else a project."""
        kept = self.wanted or self.cursor_key()
        self.wanted = None
        self.fill_table()
        row = resting_row(self.row_keys(), kept)
        if row is not None:
            self.list_table.move_cursor(row=row)
        self.summary.update(summary_line(self.holder.snapshot, self.show))
        self.waiting.update(waiting_line(self.holder.snapshot).text)
        line = untracked_line(self.holder.snapshot, self.show)
        self.untracked.update(line)
        self.untracked.display = bool(line)

    def yours(self) -> list[bool]:
        """Return whether each row is a project with something in "Yours now", for `]` and `[`.

        Returns:
            One flag per row: a project whose You count is above nought.
        """
        now = self.holder.snapshot.queue.now
        waiting = {item.project for item in now if item.project is not None}
        return yours_flags(self.row_keys(), waiting)

    def panel_view(self, key: str | None) -> PanelView:
        """Return the project row's summary, as text, under the action row's `S sync` chip.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            A panel of text, with the sync key as its one action: no row here is a task.
        """
        row = "" if key is None else SYNC_ACTION  # an empty table says only why it is empty
        return PanelView("", [], row, None, self.detail_text(key))

    def detail_text(self, key: str | None) -> str:
        """Return the project's root, group, focus, CLI equivalents and where the last sync left it.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The text for the detail pane.
        """
        text = project_detail(self.holder.snapshot, key, self.show)
        project = self.project_at(key)
        if project is None:
            return text
        return f"{text}\n\n{sync_line(self.holder.synced.get(project))}"

    def project_at(self, key: str | None) -> str | None:
        """Return the project row `key` names, when it can be read; a heading or broken row is none.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The project's name, or None.
        """
        return key if key is not None and key in self.holder.snapshot.projects else None

    def refusal(self, key: str | None) -> str:
        """Return what an action key says here, where no row is a task.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The sentence to show.
        """
        return refusal(key)

    def fold(self) -> None:
        """Fold the group the cursor is on or under, the cursor onto its heading; not while finding."""
        if self.find_text:
            self.holder.say(FOLD_WHILE_FINDING, "warning")
            return
        group = group_above(self.row_keys(), self.cursor_key())
        if group is None:
            return
        self.folded |= {group}
        self.wanted = heading_key(group)
        self.reload_rows()

    def unfold(self) -> None:
        """Unfold the group the cursor is on or under; not while finding."""
        if self.find_text:
            self.holder.say(FOLD_WHILE_FINDING, "warning")
            return
        group = group_above(self.row_keys(), self.cursor_key())
        if group is None:
            return
        self.folded -= {group}
        self.reload_rows()

    def close_find(self) -> None:
        """Close the find bar, unfolding the group of the project the cursor found, so it shows."""
        group = group_above(self.row_keys(), self.cursor_key())
        if group is not None:
            self.folded -= {group}
        super().close_find()
