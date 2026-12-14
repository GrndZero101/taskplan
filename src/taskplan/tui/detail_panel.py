"""The detail panel every tab shows beside its list: title, fields, action row, runbook.

The flow: a screen builds a `detail_view.PanelView` for the row under the cursor and hands it to
`DetailPanel.show`, which keeps it and, once mounted, fills its parts (`_fill`): the title line,
the header (one `label  value` line per field), the action row, and, in a scrolling area that
starts at its top, the runbook as `runbook_markdown.RunbookMarkdown`, each code block under a bar
that copies it, or, for a row that is no task (a project's
summary, a reload hint), the view's `text` alone. A part with nothing to show is hidden.
`scroll_lines` moves the scrolling area, for Shift+↑ and Shift+↓; `shown_text` is everything the
panel shows, as plain text. `block_under` finds which runbook block a widget, such as the one
under the mouse, belongs to, for `c h`.
"""

from collections.abc import Iterable

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.dom import DOMNode
from textual.widgets import Markdown, Static
from textual.widgets.markdown import MarkdownFence

from .action_links import clickable_row
from .click_map import ClickableStatic
from .detail_view import PanelView, text_view
from .runbook_markdown import RunbookMarkdown

LABEL_WIDTH = 9


def _header(view: PanelView) -> str:
    """Return the fields as lines of a label padded to one width, then its value."""
    return "\n".join(f"{label:<{LABEL_WIDTH}} {value}" for label, value in view.fields)


class DetailPanel(Vertical):
    """The selected row's detail: a task's title, fields, action row and runbook, or plain text."""

    def __init__(self, widget_id: str) -> None:
        """Build the empty panel, with id `widget_id`."""
        super().__init__(id=widget_id, classes="detail")
        self.title_line = Static(classes="detail-title", markup=False)
        self.header = Static(classes="detail-header", markup=False)
        self.row = ClickableStatic(classes="detail-row")
        self.markdown = RunbookMarkdown(classes="detail-markdown")
        self.text = Static(classes="detail-text", markup=False)
        self.scroller = VerticalScroll(
            self.markdown,
            self.text,
            classes="detail-scroll",
            can_focus=False,
            can_focus_children=False,
        )
        self.view = text_view("")

    def compose(self) -> ComposeResult:
        """Lay out the title, the header, the action row, then the scrolling runbook.

        Yields:
            The panel's parts, top to bottom.
        """
        yield self.title_line
        yield self.header
        yield self.row
        yield self.scroller

    def on_mount(self) -> None:
        """Show the view given before the panel was mounted."""
        self._fill()

    def show(self, view: PanelView) -> None:
        """Show `view`: from the top of its runbook for another task, where it was for the same one.

        A tab shows its row's view again whenever it comes back to the front, as when a menu
        closes; keeping the scroll then keeps the block a copy scrolled to on screen.

        Args:
            view: What to show.
        """
        same_task = view.task_key != "" and view.task_key == self.view.task_key
        self.view = view
        if self.is_mounted:
            self._fill(keep_scroll=same_task)

    def _fill(self, *, keep_scroll: bool = False) -> None:
        """Fill each part from the view, hiding those it leaves empty; scroll home unless kept."""
        view = self.view
        self.title_line.update(view.title)
        self.title_line.display = bool(view.title)
        self.header.update(_header(view))
        self.header.display = bool(view.fields)
        self._fill_row()
        runbook = view.runbook
        self.markdown.show_task(view.task_key, len(runbook.blocks) if runbook is not None else 0)
        document = runbook.markdown if runbook is not None else ""
        if not keep_scroll or document != self.markdown.source:
            self.markdown.update(document)
        self.markdown.display = runbook is not None
        self.text.update(view.text or "")
        self.text.display = view.text is not None
        if not keep_scroll:
            self.scroller.scroll_home(animate=False)

    def _fill_row(self) -> None:
        """Show the action row's chips, wrapped to the panel's width; hidden when it is empty."""
        width = self.row.content_region.width or self.size.width
        self.row.show(clickable_row(self.view.row, width))
        self.row.display = bool(self.view.row)

    def on_resize(self) -> None:
        """Wrap the action row's chips again for the panel's new width."""
        self._fill_row()

    def scroll_lines(self, lines: int) -> None:
        """Scroll the runbook by `lines`: down when positive, up when negative.

        Args:
            lines: How many lines to move.
        """
        self.scroller.scroll_relative(y=lines, animate=False)

    def shown_text(self) -> str:
        """Return everything the panel shows, as plain text: the runbook as its markdown.

        Returns:
            The title, the fields, the action row and the runbook, or the text, one per line.
        """
        view = self.view
        runbook = view.runbook.markdown if view.runbook is not None else None
        parts = [view.title, _header(view), view.row, runbook, view.text]
        return "\n".join(part for part in parts if part)


def _fence_of(node: DOMNode | None) -> MarkdownFence | None:
    """Return the code block `node` is, or sits inside; None when it is in none."""
    while node is not None and not isinstance(node, MarkdownFence):
        node = node.parent
    return node


def _block_number(fence: MarkdownFence) -> int | None:
    """Return `fence`'s number among its Markdown's code blocks, from 1; None outside a panel."""
    markdown = fence.parent
    while markdown is not None and not isinstance(markdown, Markdown):
        markdown = markdown.parent
    if markdown is None or not markdown.has_class("detail-markdown"):
        return None
    fences = list(markdown.query(MarkdownFence))
    return fences.index(fence) + 1


def block_under(nodes: Iterable[DOMNode | None]) -> int | None:
    """Return the runbook block number of the first of `nodes` inside a detail panel's code block.

    The runbook numbers its code blocks in reading order, as Markdown draws them, so a block's
    place among the panel's code blocks is its number.

    Args:
        nodes: Widgets to try in order, such as those holding the selection, then the one under
            the mouse.

    Returns:
        The block's number, from 1, or None when none of `nodes` is in a panel's code block.
    """
    for node in nodes:
        fence = _fence_of(node)
        number = _block_number(fence) if fence is not None else None
        if number is not None:
            return number
    return None
