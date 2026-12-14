"""The order of the board's rows: by name, by percent done, or by percent of milestones done.

`sorted_rows` is the one entry point. By name, it sorts every row alphabetically. By a figure, it
splits off the rows without one (`_figure`: no work, no milestones, or unreadable), sorts the rest
by name and then, stably, by the figure, so ties stay in name order, and puts the rows without a
figure last, by name, whichever way the figure runs.
"""

from enum import StrEnum
from typing import Any

from .progress import Progress, percent_of


class BoardSort(StrEnum):
    """What the board's rows are ordered by."""

    alphabetical = "name"
    done = "done"
    milestones = "milestones"


def _name(row: dict[str, Any]) -> str:
    """Return a row's project name, the key every order falls back to."""
    return row["name"]


def _figure(row: dict[str, Any], by: BoardSort, section: str) -> int | None:
    """Return the percent `by` names for a row; None when unreadable or there is none."""
    if not row["available"]:
        return None
    progress: Progress = row[section]["progress"]
    if by is BoardSort.milestones:
        return percent_of(progress.milestones.done, progress.milestones.total)
    return progress.percent


def sorted_rows(
    rows: list[dict[str, Any]], by: BoardSort, *, descending: bool = False, section: str = "status"
) -> list[dict[str, Any]]:
    """Return `rows` ordered `by` name or a percent; rows without the percent go last.

    `section` is the member of a readable row holding its `progress`: `status` on the status
    board, `tree` on the tree board.

    Args:
        rows: The board's rows, each a mapping with `name` and `available`.
        by: What to order by.
        descending: Order the figure from high to low; rows without one still go last.
        section: The row member holding its `progress`.

    Returns:
        A new list of the rows in order.
    """
    by_name = sorted(rows, key=_name)
    if by is BoardSort.alphabetical:
        return by_name[::-1] if descending else by_name
    ranked: list[tuple[int, dict[str, Any]]] = []
    unranked: list[dict[str, Any]] = []
    for row in by_name:
        figure = _figure(row, by, section)
        if figure is None:
            unranked.append(row)
        else:
            ranked.append((figure, row))
    # A stable sort: rows with the same figure keep their name order, in either direction.
    ranked.sort(key=_first, reverse=descending)
    ordered = [row for _, row in ranked]
    return ordered + unranked


def _first(pair: tuple[int, dict[str, Any]]) -> int:
    """Return the figure of a `(figure, row)` pair."""
    return pair[0]
