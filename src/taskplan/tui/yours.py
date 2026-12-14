"""Which rows `]` and `[` stop on, on every `tp ui` tab, with no Textual.

A tab flags the owner's rows with `yours_flags`, over the table's own keys, which the find bar may
have narrowed; `flagged` turns a tab's unnarrowed rows and their flags into the set of keys to
flag. `next_yours` gives the row the cursor moves to, wrapping, never a heading.
"""

from collections.abc import Collection, Sequence

from .overview import HEADING_PREFIX
from .rows import Row


def flagged(rows: Sequence[Row], flags: Sequence[bool]) -> set[str]:
    """Return the keys of the rows whose flag, in the same order, is set.

    Args:
        rows: A tab's rows, in order.
        flags: One flag per row.

    Returns:
        The flagged rows' keys.
    """
    return {row.key for row, flag in zip(rows, flags, strict=True) if flag}


def next_yours(keys: Sequence[str], yours: Sequence[bool], at: int, step: int) -> int | None:
    """Return the next row from row `at`, `step` at a time and wrapping, that is the owner's.

    Args:
        keys: The table's row keys, in order; a heading's is never one.
        yours: Whether each row, in the same order, is an open task of the owner's.
        at: The cursor's row.
        step: 1 for the next row, -1 for the previous one.

    Returns:
        The row's index, which is `at` itself when it is the only one; None when there is none.
    """
    count = len(keys)
    for distance in range(1, count + 1):
        row = (at + step * distance) % count
        if yours[row] and not keys[row].startswith(HEADING_PREFIX):
            return row
    return None


def yours_flags(keys: Sequence[str], wanted: Collection[str]) -> list[bool]:
    """Return, for each row key, whether `]` and `[` stop on it.

    Args:
        keys: The table's row keys, in order.
        wanted: The keys of the owner's rows.

    Returns:
        One flag per key: whether it is in `wanted`.
    """
    return [key in wanted for key in keys]
