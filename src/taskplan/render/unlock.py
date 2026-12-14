"""Draw `tp plan unlock`: the summary line, then the chain as an indented tree, one node a line.

`unlock_view` writes `summary_text` first, then `_node_lines` walks the tree depth first, with a
stack of `_Pending` nodes rather than recursion so a chain thousands deep still draws, giving
each node a `_NodeLine`: its connector prefix, id and label (the words of `LABEL_WORDS`), the
not-on-main note and the detail are kept whole, and only the title is cut when the line is wide.
"""

import dataclasses
from collections.abc import Iterator
from typing import NamedTuple

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, Group, RenderResult
from rich.text import Text

from ..config import Icons
from ..unlock import LABEL_WORDS, NOT_ON_MAIN, UnlockNode, UnlockTree, summary_text
from .lines import Connectors, connectors_for

_STYLES = {
    "you": "magenta",
    "agent": "cyan",
    "blocked": "red",
    "stuck": "red",
    "parked": "dim italic",
    "met": "green",
    "done_not_on_main": "yellow",
    "missing": "red",
    "unreadable": "red",
    "repeat": "dim",
    "waiting": "dim",
}


@dataclasses.dataclass(frozen=True)
class _NodeLine:
    """One node's line: whole except its title, which gives way to the width."""

    prefix: str
    node: UnlockNode

    def _tail(self) -> Text:
        """Return the label, the not-on-main note and the detail, which are never cut."""
        node = self.node
        tail = Text(f"  {LABEL_WORDS[node.label]}", style=_STYLES[node.label])
        if node.not_on_main:
            tail.append(NOT_ON_MAIN, style="yellow")
        if node.detail:
            tail.append(f": {node.detail}", style="dim")
        return tail

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Yield the line, its title truncated to what the width leaves."""
        head = Text(self.prefix)
        head.append(self.node.id, style="bold")
        tail = self._tail()
        room = options.max_width - cell_len(head.plain) - cell_len(tail.plain) - 2
        line = head
        if self.node.title and room > 0:
            title = Text(self.node.title)
            title.truncate(room, overflow="ellipsis")
            line.append("  ")
            line.append_text(title)
        line.append_text(tail)
        yield line


class _Pending(NamedTuple):
    """A node still to draw: the prefix of its parent's children, and whether it is the last."""

    node: UnlockNode
    prefix: str
    last: bool


def _children_of(node: UnlockNode, prefix: str) -> list[_Pending]:
    """Return `node`'s children to draw under `prefix`, last first, for a stack to pop in order."""
    count = len(node.children)
    pending: list[_Pending] = []
    for position, child in enumerate(node.children, start=1):
        pending.append(_Pending(child, prefix, last=position == count))
    pending.reverse()
    return pending


def _node_lines(root: UnlockNode, connectors: Connectors) -> Iterator[_NodeLine]:
    """Yield the lines of everything beneath `root`, each indented under its parent, depth first."""
    stack = _children_of(root, "")
    while stack:
        pending = stack.pop()
        last = pending.last
        yield _NodeLine(
            pending.prefix + (connectors.last if last else connectors.branch), pending.node
        )
        deeper = pending.prefix + (connectors.gap if last else connectors.stem)
        stack.extend(_children_of(pending.node, deeper))


def unlock_view(tree: UnlockTree, icons: Icons) -> Group:
    """Return the summary line and the tree for a terminal.

    Args:
        tree: The walk to draw.
        icons: The icon set, which picks the tree's connectors.

    Returns:
        The summary line, the root's line, then one line for each node beneath it.
    """
    connectors = connectors_for(icons)
    root = _NodeLine("", tree.root)
    return Group(Text(summary_text(tree)), root, *_node_lines(tree.root, connectors))
