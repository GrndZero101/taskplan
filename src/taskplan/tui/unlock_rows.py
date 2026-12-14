"""The unlock screen's rows, with no Textual.

`unlock_layout` walks the tree in pre-order with a stack of `_Placed` nodes, never recursion, so
a chain thousands deep still lays out. `_add_row` writes each node's row, its ID cell indented by
`_indent`, its Who cell worded by `_who`, its key made unique by `_key`, and links the row to its
parent's row in `UnlockLayout.parents`, for the find bar. `unlock_rows` is the layout's rows alone.
`unlock_yours` flags, in the same order (`unlock.preorder`), the rows whose Who is "you", where
`]` and `[` stop.
`unlock_summary` is `unlock.summary_text`, so the screen and `tp plan unlock` say the same line.
"""

from collections import Counter
from typing import NamedTuple

from taskplan.unlock import (
    LABEL_WORDS,
    NOT_ON_MAIN,
    UnlockNode,
    UnlockTree,
    preorder,
    summary_text,
)

from .rows import Row

# The title last, so it is the column a narrow screen cuts, never the id or who holds it.
UNLOCK_COLUMNS = ("ID", "Who", "Title")
_INDENT = "  "
_BRANCH = "└ "


def _indent(node: UnlockNode, depth: int) -> str:
    """Return the node's id, two spaces in per level and `└ ` before a non-root id."""
    if depth == 0:
        return node.id
    return f"{_INDENT * depth}{_BRANCH}{node.id}"


def _who(node: UnlockNode) -> str:
    """Return who holds the node: its label's words, plus where it is not on main and why."""
    who = LABEL_WORDS[node.label]
    if node.not_on_main:
        who += NOT_ON_MAIN
    if node.detail:
        who += f": {node.detail}"
    return who


def _key(node: UnlockNode, seen: Counter[str]) -> str:
    """Return the node's id, suffixed `#n` from its second occurrence on, so keys are unique."""
    seen[node.id] += 1
    occurrence = seen[node.id]
    return node.id if occurrence == 1 else f"{node.id}#{occurrence}"


class UnlockLayout(NamedTuple):
    """The unlock tree's rows, and each row's key mapped to the key of the row it sits under."""

    rows: list[Row]
    parents: dict[str, str]


class _Placed(NamedTuple):
    """A node still to lay out: how deep it sits, and the key of the row it sits under."""

    node: UnlockNode
    depth: int
    parent: str | None


def _add_row(placed: _Placed, seen: Counter[str], laid: UnlockLayout) -> str:
    """Return the key of `placed`'s row, once added to `laid` under its parent's row."""
    node = placed.node
    key = _key(node, seen)
    laid.rows.append(Row(key, (_indent(node, placed.depth), _who(node), node.title)))
    if placed.parent is not None:
        laid.parents[key] = placed.parent
    return key


def unlock_layout(tree: UnlockTree) -> UnlockLayout:
    """Return the unlock tree as rows, in pre-order, with the row each sits under.

    Args:
        tree: The walk to lay out.

    Returns:
        One row per node, keyed by qualified id (`#n` after the first of a repeated id), and each
        row but the root's mapped to its parent's key.
    """
    laid = UnlockLayout([], {})
    seen: Counter[str] = Counter()
    stack = [_Placed(tree.root, 0, None)]
    while stack:
        placed = stack.pop()
        key = _add_row(placed, seen, laid)
        for child in reversed(placed.node.children):
            stack.append(_Placed(child, placed.depth + 1, key))
    return laid


def unlock_rows(tree: UnlockTree) -> list[Row]:
    """Return the unlock tree as rows, in pre-order.

    Args:
        tree: The walk to lay out.

    Returns:
        One row per node, keyed by qualified id (`#n` after the first of a repeated id).
    """
    return unlock_layout(tree).rows


def unlock_yours(tree: UnlockTree) -> list[bool]:
    """Return, for each row `unlock_rows` gives, whether its Who is "you".

    Args:
        tree: The walk laid out.

    Returns:
        One flag per row, in pre-order; a repeated node reads "see above", never "you".
    """
    flags: list[bool] = []
    for node in preorder(tree.root):
        flags.append(node.label == "you")
    return flags


def unlock_summary(tree: UnlockTree) -> str:
    """Return the one-line summary under the tree.

    Args:
        tree: The walk to summarise.

    Returns:
        The same text `tp plan unlock` prints.
    """
    return summary_text(tree)
