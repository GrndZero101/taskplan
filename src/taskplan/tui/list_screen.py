"""What every `tp ui` tab shares: `ListScreen`, a table beside a detail pane, and its find bar.

The flow: `TpApp` registers one Textual mode per tab, each built from a `ListScreen` subclass
(`projects_screen`, `mine_screen`, `project_screen`, `unlock_screen`), whose `tab` names its mode
and whose `BINDINGS` are the footer keys of that tab. It lays out the common frame (`compose`): the
`TabBar`, an optional title line (`title_part`), the `body` (`list_part` beside the detail pane,
stacked under it below `STACK_BELOW` columns, `lay_out`) and the footer. A screen re-reads its rows
from the app's snapshot (`SnapshotHolder`) whenever it comes back to the front
(`on_screen_resume` -> `reload_rows` -> `read_rows`, then `show_detail` and `show_bar`), so a count
changed on another tab is right on return; it keeps its cursor meanwhile, and `aim_at` asks for a
row to land on at the next read. `show_detail` fills the `DetailPanel` with `panel_view` of the row
under the cursor: the task the row names (`task_of`, then `detail.selected_at`) as
`detail_view.task_view`, with the tab's `panel_extra` at the end of its runbook; any other row as
`detail_text` alone. `refusal` says why an action key finds no task here, and `project_at` which
project Enter opens. The app's action keys read `table()`, `pane()` and `task_key()`.

`]` and `[` (`step_yours`) move to the next or previous row of the owner's, as each tab's `yours`
flags them; `NOTHING_YOURS` says a tab has none. `SHOW_MENU` names the `v` menu of a tab that has
one.

Every tab has a `FindBar` under its body, hidden until `/` (`open_find`). As the owner types,
`find_changed` -> `narrow_to` keeps the rows `find.narrow` keeps: `fill_table` narrows `rows()`,
each row kept with what it belongs under (`find_parents`: by default the heading above it; on
Unlock the row above it in the chain), and `lay_rows` lays them out again without re-reading the
snapshot; `kept_keys` says which rows a re-read will keep, for Mine's advance. The cursor stays
on its row when that row is kept, else lands on the first kept row that is no heading
(`overview.settled_row`). Enter in the bar goes back to the list, the rows still narrowed
(`leave_find`); Escape in it (`close_find`) clears it, hides it and shows every row again.
`forget_find` drops the find without laying out, for a tab about to show another project or
target. Because the rows a tab shows may be narrowed, `yours` flags the table's own keys
(`row_keys`), never the unnarrowed rows by position (`flagged`).
"""

from collections.abc import Mapping
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import DataTable, Footer, Input

from .decision_rows import decision_entries
from .detail import no_task_text, selected_at
from .detail_panel import DetailPanel
from .detail_view import PanelView, task_view, text_view
from .divider import Divider
from .find import narrow, no_match_text
from .holder import SnapshotHolder
from .keys import Tab
from .list_tables import row_index, table_keys
from .overview import settled_row
from .rows import HEADING, Row
from .split import Split, fractions, share_at, share_of
from .tabs import BarState, TabBar, tab_bar_text
from .widgets import refill_table
from .yours import next_yours

STACK_BELOW = 100  # columns: narrower than this, the detail pane sits under the list
NOTHING_YOURS = "nothing of yours here"
FOLD_WHILE_FINDING = "clear the find (Esc) to fold"


class FindBar(Input):
    """The find bar under a tab's list: hidden until `/`; Escape clears it and hides it."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "screen.close_find", "Clear the find", show=False),
    ]


class ListScreen(Screen[None]):
    """A tab: one or more tables beside a detail pane, framed; the app's action keys read it."""

    tab: ClassVar[Tab]
    COLUMNS: ClassVar[tuple[str, ...]] = ()
    SHOW_MENU: ClassVar[str | None] = None  # the `v` menu's name in `keys.CHORDS`, if any
    FIND_BY_KEY: ClassVar[bool] = (
        False  # whether the find bar matches a row's key, not only its cells
    )

    def __init__(self, holder: SnapshotHolder, table: DataTable, pane: DetailPanel) -> None:
        """Show `table` beside `pane`, with rows read from `holder.snapshot`."""
        super().__init__()
        self.holder = holder
        self.list_table = table
        self.list_widget: Widget = table  # what `list_part` gives, once composed
        self.divider = Divider()
        self.detail_pane = pane
        self.tab_bar = TabBar(classes="tab-bar")
        self.body = Horizontal(classes="body")
        self.find_bar = FindBar(
            placeholder="find: type to narrow · Enter: to the list · Esc: clear"
        )
        self.find_bar.add_class("find-bar")
        self.find_bar.display = False
        self.find_text = ""
        self.wanted: str | None = None

    def compose(self) -> ComposeResult:
        """Lay out the frame: the tab bar, the title line if any, the body, the find bar, the footer.

        Yields:
            The tab bar; the title line; the list beside the detail pane; the find bar, hidden;
            then the footer.
        """
        yield self.tab_bar
        title = self.title_part()
        if title is not None:
            yield title
        self.list_widget = self.list_part()
        with self.body:
            yield self.list_widget
            yield self.divider
            yield self.detail_pane
        yield self.find_bar
        yield Footer()

    def title_part(self) -> Widget | None:
        """Return the line between the tab bar and the body; by default, none.

        Returns:
            The title line, or None.
        """
        return None

    def list_part(self) -> Widget:
        """Return what sits beside the detail pane; by default, the table.

        Returns:
            The table, or a column holding it.
        """
        return self.list_table

    def on_mount(self) -> None:
        """Add the table's columns and fit the body to the width; the rows come when shown."""
        self.list_table.add_columns(*self.COLUMNS)
        self.lay_out()

    def on_resize(self) -> None:
        """Fit the body and the tab bar to the new width."""
        self.lay_out()
        self.show_bar()

    def on_screen_resume(self) -> None:
        """Fit the body to the width and re-read the rows each time this tab comes to the front."""
        self.lay_out()
        self.reload_rows()

    def lay_out(self) -> None:
        """Stack the detail pane under the list when the app is narrower than `STACK_BELOW`.

        Then divide the body as the owner's split says: across its width, or its height when
        stacked; with no split set, the stylesheet's.
        """
        stacked = self.is_stacked()
        self.body.set_class(stacked, "stacked")
        parts = (self.list_widget, self.divider, self.detail_pane)
        _apply_split(parts, self.holder.split, stacked=stacked)

    def is_stacked(self) -> bool:
        """Return whether the detail pane sits under the list, as below `STACK_BELOW` columns.

        Returns:
            True when stacked.
        """
        return self.app.size.width < STACK_BELOW

    def share_at(self, x: int, y: int) -> int:
        """Return the detail pane's share with the divider at column `x`, row `y` of the screen.

        Args:
            x: The pointer's column on the screen.
            y: The pointer's row on the screen.

        Returns:
            The share in percent, within the split's bounds.
        """
        body = self.body.region
        if self.is_stacked():
            return share_at(y, body.y, body.height)
        return share_at(x, body.x, body.width)

    def detail_share(self) -> int:
        """Return the detail pane's share of the body now, along the split.

        Returns:
            The share in percent, rounded to a step.
        """
        pane = self.detail_pane.outer_size
        body = self.body.size
        if self.is_stacked():
            return share_of(pane.height, body.height)
        return share_of(pane.width, body.width)

    def show_menu(self) -> str:
        """Return the name of this tab's `v` menu in `keys.CHORDS`.

        Returns:
            The menu's name.

        Raises:
            TypeError: When the tab has none, though `keys.KEYS` gives `v` to it.
        """
        if self.SHOW_MENU is None:
            message = f"tab {self.tab} has no v menu; set SHOW_MENU or take {self.tab} off v's tabs"
            raise TypeError(message)
        return self.SHOW_MENU

    def table(self) -> DataTable:
        """Return the focused table.

        Returns:
            The table the app's action keys act on.
        """
        return self.list_table

    def pane(self) -> DetailPanel:
        """Return the detail panel.

        Returns:
            The panel beside the table.
        """
        return self.detail_pane

    def subject(self) -> str | None:
        """Return what this tab shows, for the history; by default, nothing beyond the tab.

        Returns:
            The project or target shown, or None.
        """
        return None

    def context(self) -> str:
        """Return the context line at the right end of the tab bar; by default, none.

        Returns:
            The context, or an empty string.
        """
        return ""

    def rows(self) -> list[Row]:
        """Return the table's rows from the holder's snapshot; a screen with none has none.

        Returns:
            The rows, in order.
        """
        return []

    def aim_at(self, key: str) -> None:
        """Put the cursor on row `key` at the next read, now if this tab is in front.

        Args:
            key: The row key to land on; ignored when no row has it.
        """
        self.wanted = key
        self.reload_if_shown()

    def reload_if_shown(self) -> None:
        """Re-read the rows now when this tab is in front; otherwise it does when it comes back."""
        if self.is_mounted and self.is_active:
            self.reload_rows()

    def reload_rows(self) -> None:
        """Re-read the snapshot into the table, then show the detail and the tab bar."""
        self.read_rows()
        self.show_detail()
        self.show_bar()

    def read_rows(self) -> None:
        """Re-read the snapshot into the table, keeping the cursor's row unless one was asked for."""
        self.fill_table()
        wanted, self.wanted = self.wanted, None
        if wanted is not None:
            self.land(self.list_table, wanted)

    def fill_table(self) -> None:
        """Put the rows the find bar keeps into the table, keeping the cursor on the same row key."""
        rows = self.rows()
        kept = narrow(rows, self.find_text, self.find_parents(rows), by_key=self.FIND_BY_KEY)
        texts = [(row.key, row.texts()) for row in kept]
        refill_table(self.list_table, texts)

    def find_parents(self, rows: list[Row]) -> Mapping[str, str] | None:
        """Return what each row belongs under, for the find bar; by default, the heading above.

        Args:
            rows: The tab's rows, in order.

        Returns:
            Each row key mapped to its milestone's or heading's key, or None for the heading above.
        """
        del rows
        return None

    def lay_rows(self) -> None:
        """Lay the rows last read out into the table again, without reading the snapshot."""
        self.fill_table()

    def redraw(self) -> None:
        """Lay the rows out again, then show the detail and the tab bar."""
        self.lay_rows()
        self.show_detail()
        self.show_bar()

    def fold(self) -> None:
        """Fold what the cursor is on or under: nothing, on a tab with no folds."""

    def unfold(self) -> None:
        """Unfold what the cursor is on: nothing, on a tab with no folds."""

    def open_find(self) -> None:
        """Show the find bar and type into it; any text already in it stays."""
        self.find_bar.display = True
        self.find_bar.focus()

    def narrow_to(self, text: str) -> None:
        """Keep only the rows holding `text`, the cursor on its row if kept, else the first kept.

        Args:
            text: The find bar's text, its outer whitespace ignored; blank shows every row again.
        """
        text = text.strip()
        if text == self.find_text:
            return
        kept = self.cursor_key()
        self.find_text = text
        self.lay_rows()
        row = settled_row(self.row_keys(), kept)
        if row is not None:
            self.list_table.move_cursor(row=row)
        self.show_detail()
        self.show_bar()

    def close_find(self) -> None:
        """Clear the find bar and hide it, show every row again, and go back to the list."""
        self.hide_find()
        self.table().focus()
        self.narrow_to("")

    def forget_find(self) -> None:
        """Clear the find bar and hide it, leaving the rows to the next read to lay out."""
        self.hide_find()
        self.find_text = ""

    def hide_find(self) -> None:
        """Empty the find bar and hide it."""
        self.find_bar.value = ""
        self.find_bar.display = False

    def action_close_find(self) -> None:
        """Clear the find bar and hide it: Escape in it."""
        self.close_find()

    @on(Input.Changed, ".find-bar")
    def find_changed(self, event: Input.Changed) -> None:
        """Narrow the rows to the find bar's text as it changes.

        Args:
            event: The change, holding the bar's text.
        """
        self.narrow_to(event.value)

    @on(Input.Submitted, ".find-bar")
    def find_submitted(self) -> None:
        """Go back to the list with the rows still narrowed: Enter in the find bar."""
        self.leave_find()

    def leave_find(self) -> None:
        """Go back to the list, the rows still narrowed; an empty find bar hides."""
        if not self.find_text:
            self.find_bar.display = False
        self.table().focus()

    def row_keys(self) -> list[str]:
        """Return the table's row keys, in display order.

        Returns:
            One key per row in the table.
        """
        return table_keys(self.list_table)

    def kept_keys(self) -> list[str]:
        """Return the keys of the rows the find bar keeps, as read now, headings left out.

        Returns:
            The keys, in order: what the table shows once it is laid out again.
        """
        rows = self.rows()
        kept = narrow(rows, self.find_text, self.find_parents(rows), by_key=self.FIND_BY_KEY)
        return [row.key for row in kept if not row.key.startswith(HEADING)]

    def land(self, table: DataTable, key: str) -> bool:
        """Move `table`'s cursor to row `key`, when it has that row.

        Args:
            table: The table to land in.
            key: The row key to land on.

        Returns:
            True when the cursor moved to that row.
        """
        index = row_index(table, key)
        if index is None:
            return False
        table.move_cursor(row=index)
        return True

    def show_bar(self) -> None:
        """Show the tab bar: this tab on top, what the others hold, and this tab's context."""
        holder = self.holder
        state = BarState(
            active=self.tab,
            mine_count=len(holder.snapshot.queue.now),
            project=holder.subject_of(Tab.project),
            unlock_target=holder.subject_of(Tab.unlock),
            context=self.context(),
            decisions_count=len(decision_entries(holder.snapshot)),
        )
        width = self.app.size.width
        self.tab_bar.show(tab_bar_text(state, width, rounded=holder.nerd_font))

    def cursor_key(self) -> str | None:
        """Return the key of the row under the cursor.

        Returns:
            The key, or None for an empty table.
        """
        table = self.table()
        if table.row_count == 0:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        return str(key) if key is not None else None

    def task_key(self) -> str | None:
        """Return the key the app looks the cursor's task up by.

        Returns:
            The task key of the row under the cursor, or None for an empty table.
        """
        return self.task_of(self.cursor_key())

    def task_of(self, key: str | None) -> str | None:
        """Return the key row `key`'s task is looked up by: by default, the row's own key.

        Args:
            key: A row key, or None for an empty table.

        Returns:
            The task key, or None.
        """
        return key

    def project_at(self, key: str | None) -> str | None:
        """Return the project Enter opens from row `key`; by default, none.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The project's name, or None when Enter opens nothing here.
        """
        del key
        return None

    def yours(self) -> list[bool]:
        """Return whether each row, in order, is an open task of the owner's; by default, none is.

        Returns:
            One flag per row in the table, for `]` and `[`.
        """
        return [False for _ in self.row_keys()]

    def step_yours(self, step: int) -> str | None:
        """Move the cursor to the next row of the owner's, `step` at a time, wrapping around.

        Args:
            step: 1 for the next row, -1 for the previous one.

        Returns:
            Why the cursor did not move, or None when it did.
        """
        table = self.list_table
        row = next_yours(self.row_keys(), self.yours(), table.cursor_row, step)
        if row is None:
            return NOTHING_YOURS
        table.move_cursor(row=row)
        return None

    def show_detail(self) -> None:
        """Fill the detail panel for the row under the cursor, or say the find keeps no row."""
        key = self.cursor_key()
        if key is None and self.find_text:
            self.detail_pane.show(text_view(no_match_text(self.find_text)))
            return
        self.detail_pane.show(self.panel_view(key))

    def panel_view(self, key: str | None) -> PanelView:
        """Return what the panel shows for row `key`: its task, or else `detail_text`.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The task's panel, or a panel of text alone.
        """
        snapshot = self.holder.snapshot
        current = selected_at(snapshot, self.task_of(key))
        if current is None:
            return text_view(self.detail_text(key))
        return task_view(snapshot, current, self.panel_extra())

    def panel_extra(self) -> str:
        """Return markdown to end a task's runbook with on this tab; by default, none.

        Returns:
            The markdown, or an empty string.
        """
        return ""

    def detail_text(self, key: str | None) -> str:
        """Return the panel's text for row `key`, which names no task loaded now.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            That nothing waits, for an empty table; else a reload hint.
        """
        return no_task_text(key)

    def refusal(self, key: str | None) -> str | None:
        """Return why an action key finds no task on row `key`, or None to say nothing.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The sentence to show, or None.
        """
        del key
        return None


def _apply_split(parts: tuple[Widget, Widget, Widget], split: Split, *, stacked: bool) -> None:
    """Size the list and the pane along the body as `split` says; clear the sizes with none set.

    `parts` is the list, the divider and the pane; zoomed, the list and the divider are hidden.
    """
    listing, divider, pane = parts
    listing.display = not split.zoomed
    divider.display = not split.zoomed
    weights = fractions(split)
    for widget in (listing, pane):
        widget.styles.width = None
        widget.styles.height = None
    if weights is None:
        return
    list_weight, pane_weight = weights
    if stacked:
        listing.styles.height = f"{max(list_weight, 1)}fr"
        pane.styles.height = f"{pane_weight}fr"
        return
    listing.styles.width = f"{max(list_weight, 1)}fr"
    pane.styles.width = f"{pane_weight}fr"
