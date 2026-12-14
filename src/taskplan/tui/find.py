"""The find bar's narrowing: which of a tab's rows a typed text keeps, with no Textual.

The flow: a screen hands `narrow` its rows, the find bar's text and, when its rows nest, a map
from each row key to the key it belongs under (a milestone, a heading, or the row above it in an
unlock chain). Blank text keeps every row. `narrow` keeps every
row that is no heading and has a cell holding the text, case-folded (`_matches`), or, with
`by_key`, whose key holds it, as a project tab's row key is the task's qualified id. For each kept
row it then keeps what it belongs under, all the way up (`_ancestors`), so a task keeps its
milestone and a row keeps its heading. Without a map, each row belongs under the heading above it
(`rows.heading_of`). A heading is never kept for its own text, only for a row under it, so a
heading with nothing under it never shows alone. `no_match_text` is what the detail panel says
when nothing is kept.
"""

from collections.abc import Mapping, Sequence

from rich.text import Text

from .rows import HEADING, Row, heading_of


def narrow(
    rows: Sequence[Row],
    text: str,
    parent_of: Mapping[str, str] | None = None,
    *,
    by_key: bool = False,
) -> list[Row]:
    """Return the rows that hold `text`, with every row they belong under, in their order.

    Args:
        rows: A tab's rows, in order; a key starting `#` is a heading.
        text: What the owner typed; matched case-folded, without its outer whitespace, against
            each cell's plain text.
        parent_of: Each row key mapped to the key it belongs under, a milestone's or a heading's;
            None places each row under the heading above it.
        by_key: Whether a row whose key holds `text` is kept too, as one with such a cell is.

    Returns:
        The kept rows: every row for an empty or blank `text`; otherwise each non-heading row with
        a cell holding `text`, and what it belongs under.
    """
    needle = text.strip().casefold()
    if not needle:
        return list(rows)
    parents = heading_of(rows) if parent_of is None else parent_of
    kept: set[str] = set()
    for row in rows:
        if not row.key.startswith(HEADING) and _matches(row, needle, by_key=by_key):
            kept.add(row.key)
            kept.update(_ancestors(row.key, parents))
    return [row for row in rows if row.key in kept]


def _matches(row: Row, needle: str, *, by_key: bool) -> bool:
    """Return whether any cell of `row`, or with `by_key` its key, case-folded, holds `needle`."""
    if by_key and needle in row.key.casefold():
        return True
    for cell in row.cells:
        plain = cell.plain if isinstance(cell, Text) else cell
        if needle in plain.casefold():
            return True
    return False


def _ancestors(key: str, parents: Mapping[str, str]) -> list[str]:
    """Return the keys `key` belongs under, nearest first, stopping at a loop."""
    found: list[str] = []
    current = parents.get(key)
    while current is not None and current != key and current not in found:
        found.append(current)
        current = parents.get(current)
    return found


def no_match_text(text: str) -> str:
    """Return what the detail panel says when the find bar's text keeps no row.

    Args:
        text: The find bar's text.

    Returns:
        That no row holds it, and how to see every row again.
    """
    return f'No row here holds "{text}". Esc clears the find.'
