"""The detail panel's runbook as Textual Markdown whose code blocks wear a header bar.

The flow: `RunbookMarkdown` is Textual's `Markdown` with `RunbookFence` drawing every fenced and
indented code block (`get_block_class`). The detail panel tells it the task it shows and how many of its
code blocks are the runbook's (`show_task`); later blocks, such as a failed verify's output, are
not numbered. Each `RunbookFence` puts a one-line bar above its code (`compose`): the block's
number, which is its place among the panel's code blocks (`number`), and its language on the
left, and on the right a `⧉ copy`, and a `▶ send` when the app can send to a shell pane, each an
action link running the app's `copy_block(n)` or `send_block(n)`. The bar of the current block,
the app's current-block marker, is highlighted (`-current`); the app asks every bar to redraw
(`refresh_header`) when the marker moves, and Textual redraws one when it reuses the widget for
another document. The app answers through `BlockHost`, so this module need not import it.
"""

from typing import Protocol, runtime_checkable

from markdown_it.token import Token
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Markdown, Static
from textual.widgets.markdown import MarkdownBlock, MarkdownFence

COPY_LABEL = "⧉ copy"
SEND_LABEL = "▶ send"
CURRENT_CLASS = "-current"


@runtime_checkable
class BlockHost(Protocol):
    """What a block's bar asks the app: the current block on a task, and whether it can send."""

    def marked_block(self, task: str) -> int:
        """Return the current block's number on `task`, or 0.

        Args:
            task: The qualified id of the task the panel shows.

        Returns:
            The block's number, from 1, or 0 when no block of `task` is current.
        """
        ...

    def sends_blocks(self) -> bool:
        """Return True when a block can be sent to a shell pane.

        Returns:
            Whether the bar offers `▶ send`.
        """
        ...


class RunbookMarkdown(Markdown):
    """Markdown whose code blocks wear a header bar; told the task and its runbook's block count."""

    def __init__(self, classes: str) -> None:
        """Start showing no task.

        Args:
            classes: The widget's CSS classes.
        """
        super().__init__(classes=classes)
        self.task_key = ""
        self.block_count = 0

    def show_task(self, task_key: str, block_count: int) -> None:
        """Say which task the next update shows, and how many of its code blocks are its runbook's.

        Args:
            task_key: The task's qualified id, or "" for none.
            block_count: How many of the document's code blocks to number.
        """
        self.task_key = task_key
        self.block_count = block_count

    def get_block_class(self, block_name: str) -> type[MarkdownBlock]:
        """Return `RunbookFence` for a fenced or indented code block, else Textual's own class.

        Args:
            block_name: The markdown-it token type of the block.

        Returns:
            The widget class that draws it.
        """
        if block_name in {"fence", "code_block"}:
            return RunbookFence
        return super().get_block_class(block_name)


class RunbookFence(MarkdownFence):
    """A code block with a bar above it: number, language, copy and send.

    The bar's two parts are made with the block and kept, so redrawing it never looks them up: a
    block Textual is removing, while it replaces the document, may already have lost its bar.
    """

    def __init__(self, markdown: Markdown, token: Token, code: str) -> None:
        """Make the block and its bar's parts, empty until `refresh_header` fills them.

        Args:
            markdown: The document the block belongs to.
            token: The markdown-it token of the block.
            code: The block's code.
        """
        super().__init__(markdown, token, code)
        self.title_part = Static("", classes="block-title", markup=False)
        self.buttons_part = Static("", classes="block-buttons")

    def compose(self) -> ComposeResult:
        """Yield the header bar, then the highlighted code.

        Yields:
            The bar and the code's label.
        """
        yield Horizontal(self.title_part, self.buttons_part, classes="block-header")
        yield from super().compose()

    def on_mount(self) -> None:
        """Fill the bar once the block knows its place in the document."""
        self.refresh_header()

    async def _update_from_block(self, block: MarkdownBlock) -> None:
        """Redraw the bar when Textual reuses this widget for another document's block."""
        await super()._update_from_block(block)
        self.refresh_header()

    def number(self) -> int:
        """Return this block's place among its document's code blocks, from 1.

        Returns:
            The number, which is the runbook's for the runbook's own blocks.
        """
        fences = list(self._markdown.query(RunbookFence))
        return fences.index(self) + 1 if self in fences else 0

    def refresh_header(self) -> None:
        """Write the bar: number and language, the links when numbered, highlighted when current."""
        document = self._markdown
        task = document.task_key if isinstance(document, RunbookMarkdown) else ""
        count = document.block_count if isinstance(document, RunbookMarkdown) else 0
        number = self.number()
        numbered = task != "" and 1 <= number <= count
        language = self.lexer or "text"
        title = f"[{number}] {language}" if numbered else language
        self.title_part.update(title)
        self.buttons_part.update(self._buttons(number) if numbered else "")
        host = self.app if isinstance(self.app, BlockHost) else None
        current = numbered and host is not None and host.marked_block(task) == number
        self.set_class(current, CURRENT_CLASS)

    def _buttons(self, number: int) -> str:
        """Return the bar's action links, as markup: copy, and send when the app can."""
        links = [f"[@click=app.copy_block({number})]{COPY_LABEL}[/]"]
        host = self.app if isinstance(self.app, BlockHost) else None
        if host is not None and host.sends_blocks():
            links.append(f"[@click=app.send_block({number})]{SEND_LABEL}[/]")
        return "  ".join(links)
