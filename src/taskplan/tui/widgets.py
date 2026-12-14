"""The TUI's dialogs (a confirmation, a line of text, a choice) and refilling a table."""

from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import DataTable, Input, Label, OptionList
from textual.widgets.data_table import RowDoesNotExist

from .once_modal import OnceModal


class Confirm(OnceModal[bool]):
    """Ask before acting, showing the command: Enter runs it, Escape does not."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter", "answer(True)", "Run"),
        Binding("escape", "answer(False)", "Cancel"),
    ]

    def __init__(self, question: str) -> None:
        """Ask `question`."""
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        """Show the question and the keys.

        Yields:
            The dialog, holding the question and the keys.
        """
        with Vertical(classes="dialog"):
            yield Label(self.question, markup=False)
            yield Label("Enter runs it · Escape cancels")

    def action_answer(self, value: bool) -> None:  # noqa: FBT001 - Textual passes the action argument positionally
        """Close with `value`.

        Args:
            value: The answer to close with; True runs the command.
        """
        self.finish(value)


class TextPrompt(OnceModal[str | None]):
    """Ask for a line of text: Enter keeps it, Escape gives None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str) -> None:
        """Ask for text under `title`."""
        super().__init__()
        self.title_text = title

    def compose(self) -> ComposeResult:
        """Show the title and the input.

        Yields:
            The dialog, holding the title and the input.
        """
        with Vertical(classes="dialog"):
            yield Label(self.title_text, markup=False)
            yield Input()

    @on(Input.Submitted)
    def submitted(self, event: Input.Submitted) -> None:
        """Close with the text, or None when it is blank.

        Args:
            event: The input's submit event.
        """
        text = event.value.strip()
        self.finish(text or None)

    def action_cancel(self) -> None:
        """Close with None."""
        self.finish(None)


class Choice(OnceModal[int | None]):
    """Pick one of a few options: Enter picks the highlighted one, Escape gives None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, options: list[str]) -> None:
        """Offer `options` under `title`."""
        super().__init__()
        self.title_text = title
        self.options = options

    def compose(self) -> ComposeResult:
        """Show the title and the options.

        Yields:
            The dialog, holding the title and the option list.
        """
        with Vertical(classes="dialog"):
            yield Label(self.title_text, markup=False)
            yield OptionList(*self.options, markup=False)

    @on(OptionList.OptionSelected)
    def picked(self, event: OptionList.OptionSelected) -> None:
        """Close with the index picked.

        Args:
            event: The option list's selection event.
        """
        self.finish(event.option_index)

    def action_cancel(self) -> None:
        """Close with None."""
        self.finish(None)


def refill_table(table: DataTable, rows: list[tuple[str, list[Text]]]) -> None:
    """Replace `table`'s rows, keeping the cursor on the row with the same key, else in place.

    The scroll offset is kept too, once the new rows are laid out (`_keep_top`), so a reload
    does not jump the view; the cursor is then scrolled into view only if it fell outside it.

    Args:
        table: The table to refill.
        rows: Each row's key and its cells.
    """
    top = table.scroll_y
    where = table.cursor_coordinate.row
    kept: str | None = None
    if table.row_count:
        kept = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
    table.clear()
    for key, cells in rows:
        table.add_row(*cells, key=key)
    if table.row_count == 0:
        return
    try:
        row = table.get_row_index(kept) if kept is not None else where
    except RowDoesNotExist:
        row = min(where, table.row_count - 1)
    table.move_cursor(row=row)
    table.call_after_refresh(_keep_top, table, top)


def _keep_top(table: DataTable, top: float) -> None:
    """Scroll `table` back to `top`, then only as far as keeps its cursor in view."""
    table.scroll_to(y=top, animate=False, immediate=True)
    table.move_cursor(row=table.cursor_row)
