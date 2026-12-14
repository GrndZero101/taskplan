"""Progress: percent done over a project's work, and over its focused milestones."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic_core import to_jsonable_python

from taskplan.config import Icons
from taskplan.models import Kind, Status, Task
from taskplan.progress import Count, Figure, Totals, percent_of, project_progress, totals_of
from taskplan.render.progress import (
    AMBER,
    GREEN,
    RED,
    coloured_bar,
    percent_badge,
    percent_style,
    pie,
)
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; a `C-` id is a checkpoint, an `M-` id a milestone."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("C-"):
        data["kind"] = Kind.checkpoint
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    data.update(fields)
    return Task.model_validate(data)


def _store(*tasks: Task) -> dict[str, Task]:
    """Return `tasks` keyed by id, as the store loads them."""
    return {task.id: task for task in tasks}


def test_percent_is_floored_so_nothing_reads_100_until_finished() -> None:
    assert percent_of(199, 200) == 99
    assert percent_of(1, 3) == 33
    assert percent_of(2, 2) == 100


def test_percent_of_nothing_is_none() -> None:
    assert percent_of(0, 0) is None


def test_overall_counts_every_task_but_milestones_and_cancelled_ones() -> None:
    tasks = _store(
        _task("M-0001", status=Status.done),
        _task("T-0001", status=Status.done),
        _task("T-0002", status=Status.blocked, blocked_reason="wait"),
        _task("T-0003"),
        _task("T-0004", status=Status.cancelled),
        _task("C-0001", status=Status.done),
    )
    progress = project_progress(tasks)
    assert progress.overall == Figure(done=2, total=4, left=2, percent=50)
    assert progress.cancelled == 1


def test_focus_counts_the_children_of_every_focused_milestone_together() -> None:
    tasks = _store(
        _task("M-0001", focus=True),
        _task("M-0002", focus=True),
        _task("M-0003"),
        _task("T-0001", parent="M-0001", status=Status.done),
        _task("T-0002", parent="M-0001"),
        _task("T-0003", parent="M-0002", status=Status.done),
        _task("T-0004", parent="M-0002", status=Status.cancelled),
        _task("T-0005", parent="M-0003", status=Status.done),
    )
    focus = project_progress(tasks).focus
    assert focus is not None
    assert focus.milestones == ["M-0001", "M-0002"]
    assert focus.figure == Figure(done=2, total=3, left=1, percent=66)


def test_focus_is_none_when_no_milestone_is_focused() -> None:
    tasks = _store(_task("M-0001"), _task("T-0001", parent="M-0001"))
    assert project_progress(tasks).focus is None


def test_an_empty_store_has_no_percent() -> None:
    progress = project_progress({})
    assert progress.overall == Figure(done=0, total=0, left=0, percent=None)
    assert progress.focus is None
    assert progress.milestones == Count(done=0, total=0)


def test_milestones_count_the_done_out_of_those_not_cancelled() -> None:
    tasks = _store(
        _task("M-0001", status=Status.done),
        _task("M-0002"),
        _task("M-0003", status=Status.blocked, blocked_reason="wait"),
        _task("M-0004", status=Status.cancelled),
        _task("T-0001", status=Status.done),
    )
    assert project_progress(tasks).milestones == Count(done=1, total=3)


def test_progress_serialises_as_the_spec_json() -> None:
    tasks = _store(
        _task("M-0001", focus=True),
        _task("T-0001", parent="M-0001", status=Status.done),
        _task("T-0002"),
    )
    assert to_jsonable_python(project_progress(tasks)) == {
        "done": 1,
        "total": 2,
        "left": 1,
        "percent": 50,
        "cancelled": 0,
        "milestones": {"done": 0, "total": 1},
        "focus": {"milestones": ["M-0001"], "done": 1, "total": 1, "left": 0, "percent": 100},
        "parked": 0,
        "checkpoints": {"done": 0, "total": 0},
        "behind_owner": 0,
    }


def test_totals_of_sums_the_work_and_the_milestones_of_several_projects() -> None:
    first = project_progress(
        _store(_task("M-0001", status=Status.done), _task("T-0001"), _task("T-0002"))
    )
    second = project_progress(_store(_task("M-0001"), _task("T-0001", status=Status.done)))
    assert totals_of([first, second]) == Totals(
        done=1, total=3, left=2, percent=33, milestones=Count(done=1, total=2)
    )
    assert totals_of([]) == Totals(
        done=0, total=0, left=0, percent=None, milestones=Count(done=0, total=0)
    )


def test_checkpoints_are_counted_apart_from_cancelled_and_parked_ones() -> None:
    tasks = _store(
        _task("C-0001", status=Status.done),
        _task("C-0002"),
        _task("C-0003", status=Status.cancelled),
        _task("T-0001", status=Status.done),
    )
    progress = project_progress(tasks)
    assert progress.checkpoints == Count(done=1, total=2)
    assert progress.total == 3


def test_progress_counts_the_work_behind_the_owner() -> None:
    tasks = _store(
        _task("C-0001"),
        _task("T-0001", depends_on=["C-0001"]),
        _task("T-0002", depends_on=["T-0001"]),
        _task("T-0003"),
    )
    assert project_progress(tasks).behind_owner == 2


def test_totals_sum_checkpoints_and_behind_owner_and_split_out_tasks() -> None:
    first = project_progress(
        _store(
            _task("C-0001", status=Status.done),
            _task("T-0001", depends_on=["C-0002"]),
            _task("C-0002"),
        )
    )
    second = project_progress(_store(_task("C-0001"), _task("T-0001", status=Status.done)))
    totals = totals_of([first, second])
    assert totals.checkpoints == Count(done=1, total=3)
    assert totals.behind_owner == 1
    assert totals.tasks == Count(done=1, total=2)


def _plan(tp: Runner) -> None:
    """Add M-0001, focused, holding one done and one open task, and one task outside it."""
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    for title in ("One", "Two"):
        assert tp("add", title, "--parent", "M-0001", "--verify", OK_CMD).code == 0
    assert tp("add", "Loose", "--verify", OK_CMD).code == 0
    assert tp("focus", "M-0001").code == 0
    tp("start", "T-0001")
    assert tp("done", "T-0001").code == 0


def test_status_json_carries_progress(tp: Runner, store_root: Path) -> None:
    del store_root
    _plan(tp)
    progress = tp("--json", "status").data["progress"]
    assert progress == {
        "done": 1,
        "total": 3,
        "left": 2,
        "percent": 33,
        "cancelled": 0,
        "milestones": {"done": 0, "total": 1},
        "focus": {"milestones": ["M-0001"], "done": 1, "total": 2, "left": 1, "percent": 50},
        "parked": 0,
        "checkpoints": {"done": 0, "total": 0},
        "behind_owner": 0,
    }


def test_status_opens_with_the_progress_line(tp: Runner, store_root: Path) -> None:
    del store_root
    _plan(tp)
    first = tp("status").out.splitlines()[0]
    assert (
        first == "◔ 33% done · 1 of 3 · 2 left · 0 of 1 milestones · focus ◑ 50% (1 of 2, M-0001)"
    )


def test_status_with_ascii_icons_has_no_pies(tp: Runner, store_root: Path) -> None:
    del store_root
    _plan(tp)
    first = tp("--icons", "ascii", "status").out.splitlines()[0]
    assert first == "33% done · 1 of 3 · 2 left · 0 of 1 milestones · focus 50% (1 of 2, M-0001)"


def test_status_of_an_empty_store_says_there_is_no_work(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("status").out.splitlines()[0] == "no work yet"
    assert tp("--json", "status").data["progress"]["percent"] is None


def test_status_leaves_milestones_out_of_a_project_without_any(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    assert tp("add", "Loose", "--verify", OK_CMD).code == 0
    assert "milestones" not in tp("status").out.splitlines()[0]


# How a percent looks: its colour on the red to green scale, and its pie.


def _rgb(percent: int) -> tuple[int, int, int]:
    """Return the colour `percent_style` gives `percent`, as red, green and blue."""
    color = percent_style(percent).color
    assert color is not None
    triplet = color.get_truecolor()
    return (triplet.red, triplet.green, triplet.blue)


def test_the_scale_runs_red_through_amber_to_green() -> None:
    assert _rgb(0) == RED
    assert _rgb(50) == AMBER
    assert _rgb(99) == GREEN
    # More than three colours: every step between differs from its neighbour.
    steps = [_rgb(percent) for percent in range(0, 100, 10)]
    assert len(set(steps)) == len(steps)


def test_finished_is_bold_bright_green_and_no_work_is_dim() -> None:
    done = percent_style(100)
    assert done.bold
    assert done.color is not None
    assert done.color.name == "bright_green"
    assert percent_style(None).dim


@pytest.mark.parametrize(
    ("percent", "unicode", "nerd"),
    [
        (0, "○", "\U000f0766"),
        (1, "◔", "\U000f0a9e"),
        (50, "◑", "\U000f0aa1"),
        (99, "◕", "\U000f0aa4"),
        (100, "●", "\U000f05e0"),
    ],
)
def test_the_pie_fills_with_the_percent(percent: int, unicode: str, nerd: str) -> None:
    assert pie(percent, Icons.unicode) == unicode
    assert pie(percent, Icons.nerd) == nerd
    assert pie(percent, Icons.ascii) == ""


def test_no_work_has_no_pie() -> None:
    assert pie(None, Icons.unicode) == ""


def test_a_badge_is_the_pie_and_the_percent_in_its_colour() -> None:
    badge = percent_badge(42, Icons.unicode)
    assert badge.plain == "◑ 42%"
    assert badge.style == percent_style(42)
    assert percent_badge(42, Icons.ascii).plain == "42%"
    assert percent_badge(None, Icons.unicode).plain == "-"


def test_a_bar_takes_its_percent_colour() -> None:
    figure = Figure(done=1, total=4, left=3, percent=25)
    drawn = coloured_bar(figure, Icons.unicode)
    assert drawn.plain == "██░░░░░░"
    assert drawn.style == percent_style(25)
    assert coloured_bar(figure, Icons.ascii).plain == "##------"
