"""A task's runbook, with no Textual: its description and the text of each code block, in order.

`runbook_of` reads a task's description through `number_blocks`, which finds the code blocks,
fenced and indented, in reading order, those inside lists and quotes too (markdown-it's tokens of
`_CODE`). A block's number is its place in that order, from 1: the detail panel's bar over each
block shows it (`runbook_markdown.RunbookFence`), and the copy and send keys take it. The
`Runbook` keeps the description as written, to show, and each block's text as written, to copy.
"""

import dataclasses

from markdown_it import MarkdownIt

from ..models import Task

_CODE = frozenset({"fence", "code_block"})


@dataclasses.dataclass(frozen=True)
class Runbook:
    """The description as markdown, and the text of each of its code blocks, in order."""

    markdown: str
    blocks: list[str]


def number_blocks(markdown: str) -> Runbook:
    """Return `markdown` and the text of each of its code blocks, in reading order.

    Fenced and indented blocks count, those inside lists and quotes too.

    Args:
        markdown: The task's description.

    Returns:
        The markdown unchanged, and each block's text exactly as written, without the line break
        that ends it.
    """
    tokens = MarkdownIt("commonmark").parse(markdown)
    code = [token for token in tokens if token.type in _CODE and token.map is not None]
    blocks = [token.content.removesuffix("\n") for token in code]
    return Runbook(markdown, blocks)


def runbook_of(task: Task) -> Runbook:
    """Return the task's runbook: its description and code blocks, as the panel shows them.

    Args:
        task: The task.

    Returns:
        Its runbook.
    """
    return number_blocks(task.description.strip())
