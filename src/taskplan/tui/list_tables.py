"""The tables every `tp ui` tab lists its rows in, with no screen of their own.

`ListTable` binds Enter, down, Home and End to the key table's actions (`TABLE_ACTIONS`), ahead of
a table's own bindings, so the footer draws Move and Open. `HeadedTable` groups rows under headings,
keyed `#...`: its up, down and page keys step over a heading row (`overview.selectable_row`), and
it moves off one reached any other way (`overview.nearest_selectable`). `table_keys` and
`row_index` read a table's keys in display order.
"""

from typing import ClassVar

from textual import on
from textual.binding import BindingType
from textual.widgets import DataTable

from .keymap import bindings_of
from .keys import LISTS
from .overview import nearest_selectable, selectable_row

# The keys every tab's table binds itself: down, top, bottom and open.
TABLE_ACTIONS = ("cursor_down", "cursor_top", "cursor_bottom", "open_selected")


def table_keys(table: DataTable) -> list[str]:
    """Return the row keys of `table`, in display order.

    Args:
        table: The table to read.

    Returns:
        One key per row.
    """
    return [str(row.key.value) for row in table.ordered_rows]


def row_index(table: DataTable, key: str) -> int | None:
    """Return the index of the row keyed `key` in `table`.

    Args:
        table: The table to look in.
        key: The row key.

    Returns:
        The row's index, or None when no row has that key.
    """
    keys = table_keys(table)
    return keys.index(key) if key in keys else None


class ListTable(DataTable):
    """A tab's table, whose Enter, ↓, Home and End are the key table's, not a table's own.

    A table's own bindings come before the screen's, so without these Enter would only select,
    Home and End would scroll sideways, and the footer would draw none of Move and Open.
    """

    BINDINGS: ClassVar[list[BindingType]] = bindings_of(TABLE_ACTIONS, LISTS)


class HeadedTable(ListTable):
    """A table whose rows keyed `#...` are headings: the cursor steps over them, never rests."""

    def row_keys(self) -> list[str]:
        """Return the row keys in display order.

        Returns:
            One key per row.
        """
        return table_keys(self)

    def action_cursor_down(self) -> None:
        """Move to the next row below that is no heading; stay at the last one."""
        self._step(1)

    def action_cursor_up(self) -> None:
        """Move to the next row above that is no heading; stay at the first one."""
        self._step(-1)

    def _step(self, step: int) -> None:
        """Move the cursor `step` rows at a time until it is off the headings, if it can be."""
        row = selectable_row(self.row_keys(), self.cursor_row + step, step)
        if row is not None:
            self.move_cursor(row=row)

    @on(DataTable.RowHighlighted)
    def settle(self) -> None:
        """Move off a heading reached by a page key, a click or a jump, to the nearest row."""
        row = nearest_selectable(self.row_keys(), self.cursor_row)
        if row is not None and row != self.cursor_row:
            self.move_cursor(row=row)
