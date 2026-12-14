"""Ordering the board's rows: by name, percent done or milestones done."""

from typing import Any

from taskplan.board_order import BoardSort, sorted_rows
from taskplan.progress import Count, Progress


def _row(name: str, done: int, total: int, milestones: Count | None = None) -> dict[str, Any]:
    """Return a readable row with `done` out of `total` work and `milestones`."""
    percent = None if total == 0 else 100 * done // total
    progress = Progress(
        done=done,
        total=total,
        left=total - done,
        percent=percent,
        cancelled=0,
        milestones=milestones or Count(done=0, total=0),
        focus=None,
    )
    return {"name": name, "available": True, "status": {"progress": progress}}


def _unreadable(name: str) -> dict[str, Any]:
    """Return a row for a project that could not be read."""
    return {"name": name, "available": False, "error": {"code": "E_VALIDATION"}}


def _names(rows: list[dict[str, Any]]) -> list[str]:
    """Return the rows' names in order."""
    return [row["name"] for row in rows]


ROWS = [
    _row("delta", 1, 4, Count(done=3, total=4)),
    _row("alpha", 3, 4, Count(done=0, total=2)),
    _unreadable("broken"),
    _row("empty", 0, 0),
    _row("charlie", 1, 4, Count(done=1, total=1)),
    _row("bravo", 2, 4),
]


def test_name_is_alphabetical_and_desc_reverses_it() -> None:
    assert _names(sorted_rows(ROWS, BoardSort.alphabetical)) == [
        "alpha",
        "bravo",
        "broken",
        "charlie",
        "delta",
        "empty",
    ]
    assert _names(sorted_rows(ROWS, BoardSort.alphabetical, descending=True))[0] == "empty"


def test_done_runs_lowest_first_ties_by_name_and_no_figure_last() -> None:
    assert _names(sorted_rows(ROWS, BoardSort.done)) == [
        "charlie",
        "delta",
        "bravo",
        "alpha",
        "broken",
        "empty",
    ]


def test_done_descending_keeps_ties_by_name_and_no_figure_last() -> None:
    assert _names(sorted_rows(ROWS, BoardSort.done, descending=True)) == [
        "alpha",
        "bravo",
        "charlie",
        "delta",
        "broken",
        "empty",
    ]


def test_milestones_sorts_by_the_percent_of_milestones_done() -> None:
    assert _names(sorted_rows(ROWS, BoardSort.milestones, descending=True)) == [
        "charlie",
        "delta",
        "alpha",
        "bravo",
        "broken",
        "empty",
    ]
