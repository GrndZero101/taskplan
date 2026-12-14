"""Tab 2 of `tp ui`, Mine: what waits on the owner, across every project.

`MineScreen` lays `rows.queue_rows` out in a `HeadedTable`: "Yours now" (`#now`), "Coming up"
(`#next`), unreadable projects (`#broken`), then the agents' line or, after `v a`
(`toggle_agents`), their rows (`#agents`). After a re-read it moves the cursor off a heading
(`read_rows`); `task_of` names no task for a heading. The app lands its cursor after an action
(`aim_at`, from `TpApp._advance`). `]` and `[` stop on a "Yours now" row.
"""

from typing import ClassVar

from textual.binding import BindingType

from .advance import now_keys
from .detail import no_task_text, selected_at
from .detail_panel import DetailPanel
from .holder import SnapshotHolder
from .keymap import footer_bindings
from .keys import Tab
from .list_screen import ListScreen
from .list_tables import HeadedTable
from .overview import nearest_selectable
from .rows import HEADING, MINE_COLUMNS, Row, mine_refusal, queue_rows
from .yours import yours_flags


class MineScreen(ListScreen):
    """Tab 2: what waits on the owner across every project: "Yours now", then "Coming up"."""

    tab: ClassVar[Tab] = Tab.mine
    BINDINGS: ClassVar[list[BindingType]] = footer_bindings(Tab.mine)
    COLUMNS: ClassVar[tuple[str, ...]] = MINE_COLUMNS
    SHOW_MENU: ClassVar[str | None] = "show-mine"

    list_table: HeadedTable

    def __init__(self, holder: SnapshotHolder) -> None:
        """Show the merged queue of `holder.snapshot`, the agents' work counted on one line."""
        table = HeadedTable(id="queue", cursor_type="row")
        pane = DetailPanel("detail")
        super().__init__(holder, table, pane)
        self.agents = False

    def rows(self) -> list[Row]:
        """Return the queue's rows under their headings, then the agents' line or rows.

        Returns:
            The Mine rows.
        """
        return queue_rows(self.holder.snapshot, agents=self.agents)

    def read_rows(self) -> None:
        """Re-read the rows, keeping the cursor's row, and move it off a heading it rests on."""
        super().read_rows()
        table = self.list_table
        row = nearest_selectable(table.row_keys(), table.cursor_row) if table.row_count else None
        if row is not None and row != table.cursor_row:
            table.move_cursor(row=row)

    def toggle_agents(self) -> None:
        """List the tasks agents can take, or go back to counting them on one line."""
        self.agents = not self.agents
        self.reload_rows()

    def yours(self) -> list[bool]:
        """Return whether each row is in "Yours now", the rows `]` and `[` stop on here.

        Returns:
            One flag per row.
        """
        return yours_flags(self.list_table.row_keys(), now_keys(self.holder.snapshot))

    def project_at(self, key: str | None) -> str | None:
        """Return the project of the task row `key`; an unreadable project's row is none.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The project's name, or None.
        """
        current = selected_at(self.holder.snapshot, self.task_of(key))
        return current.project if current is not None else None

    def task_of(self, key: str | None) -> str | None:
        """Return the task key of row `key`: its own, or None for a heading.

        Args:
            key: A row key, or None for an empty table.

        Returns:
            The qualified id, or None.
        """
        return None if key is None or key.startswith(HEADING) else key

    def detail_text(self, key: str | None) -> str:
        """Return the panel's text for row `key`, which names no task loaded now.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            That nothing waits, when the cursor can rest only on a heading; else a reload hint.
        """
        return no_task_text(self.task_of(key))

    def refusal(self, key: str | None) -> str | None:
        """Return why an action key finds no task on row `key`: none here, or its project broken.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The sentence to show, or None for a task row.
        """
        return mine_refusal(key)
