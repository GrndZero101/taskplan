"""The Projects tab's sort, show and waiting line, built from plain data."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.board import ClosedProject
from taskplan.models import Task
from taskplan.queue import build_queue, merge_queues
from taskplan.tui.data import ProjectSnapshot, Snapshot
from taskplan.tui.overview import NOTHING_WAITS, overview_rows, untracked_line, waiting_line
from taskplan.tui.sorting import (
    DEFAULT_SORT,
    Figures,
    Order,
    ProjectsShow,
    Sort,
    figure_of,
    pick,
    sort_label,
)

STAMP = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _project(
    name: str, group: str | None, *tasks: Task, held: frozenset[str] = frozenset()
) -> ProjectSnapshot:
    """Return a readable project holding `tasks`, `held` ids waiting on something."""
    by_id = {task.id: task for task in tasks}
    queue = build_queue(by_id, {}, name)
    return ProjectSnapshot(name, Path(name), by_id, queue, group, held)


def _snapshot(*projects: ProjectSnapshot, closed: list[ClosedProject] | None = None) -> Snapshot:
    """Return a snapshot of `projects`."""
    merged = merge_queues(project.queue for project in projects)
    return Snapshot({project.name: project for project in projects}, closed or [], merged)


def _keys(
    snapshot: Snapshot, sort: Sort = DEFAULT_SORT, show: ProjectsShow = ProjectsShow.tracked
) -> list[str]:
    """Return the keys of the rows for `sort` and `show`."""
    return [row.key for row in overview_rows(snapshot, sort, show)]


def _estate() -> Snapshot:
    """Return three projects: b is half done and blocked, a and c are not started."""
    done = _task("T-0001", status="done")
    return _snapshot(
        _project("b", "g", done, _task("T-0002", status="blocked", blocked_reason="x")),
        _project("a", "g", _task("T-0001", owner="human"), _task("T-0002", owner="human")),
        _project("c", None, _task("T-0001")),
    )


def test_pick_same_order_reverses() -> None:
    first = pick(Sort(), Order.by_name)
    assert first == Sort(Order.by_name, reverse=False)
    assert pick(first, Order.by_name) == Sort(Order.by_name, reverse=True)
    assert pick(pick(first, Order.by_name), Order.by_name) == first
    assert pick(Sort(Order.by_name, reverse=True), Order.complete) == Sort(Order.complete)


def test_sort_label_says_order_and_direction() -> None:
    assert sort_label(Sort(Order.complete)) == "by % complete ↓"
    assert sort_label(Sort(Order.complete, reverse=True)) == "by % complete ↑"
    assert sort_label(Sort()) == "by group"


def test_name_order_is_flat_and_alphabetical() -> None:
    assert _keys(_estate(), Sort(Order.by_name)) == ["a", "b", "c"]
    assert _keys(_estate(), Sort(Order.by_name, reverse=True)) == ["c", "b", "a"]


def test_complete_order_highest_first_then_name() -> None:
    assert _keys(_estate(), Sort(Order.complete)) == ["b", "a", "c"]
    assert _keys(_estate(), Sort(Order.complete, reverse=True)) == ["a", "c", "b"]


def test_blocked_order_counts_blocked_and_held() -> None:
    assert _keys(_estate(), Sort(Order.blocked)) == ["b", "a", "c"]
    held = _project("h", None, _task("T-0001"), held=frozenset({"T-0001"}))
    estate = _estate()
    with_held = _snapshot(*estate.projects.values(), held)
    assert _keys(with_held, Sort(Order.blocked), ProjectsShow.tracked)[:2] == ["b", "h"]
    assert _keys(_estate(), Sort(Order.yours)) == ["a", "b", "c"]
    assert _keys(_estate(), Sort(Order.agents)) == ["c", "a", "b"]


def test_show_yours_keeps_projects_with_your_work_and_broken_ones() -> None:
    closed = [ClosedProject("bad", "g", Path("bad"), "E_VALIDATION", "bad config")]
    snapshot = _snapshot(
        _project("a", "g", _task("T-0001", owner="human")),
        _project("c", None, _task("T-0001")),
        closed=closed,
    )
    assert _keys(snapshot, show=ProjectsShow.yours) == ["#g", "a", "!bad"]
    assert _keys(snapshot) == ["#g", "a", "!bad", "#", "c"]


def test_show_all_puts_untracked_in_as_rows() -> None:
    closed = [ClosedProject("bare", "g", Path("bare"), "E_PROJECT_UNAVAILABLE", "no plan")]
    snapshot = _snapshot(_project("a", "g", _task("T-0001")), closed=closed)
    assert _keys(snapshot) == ["#g", "a"]
    assert _keys(snapshot, show=ProjectsShow.all) == ["#g", "a", "?bare"]
    assert _keys(snapshot, Sort(Order.by_name), ProjectsShow.all) == ["a", "?bare"]
    assert untracked_line(snapshot) == "1 untracked: bare"
    assert untracked_line(snapshot, ProjectsShow.all) == ""


def test_waiting_line_names_the_top_item() -> None:
    snapshot = _snapshot(
        _project("a", None, _task("T-0001", owner="human", title="Sign off")),
        _project("b", None, _task("T-0001", owner="human")),
    )
    line = waiting_line(snapshot)
    top = snapshot.queue.now[0]
    assert line.target == top.id
    assert line.text.startswith("▶ Waiting on you: 2 across 2 projects · frees the most: ")
    assert line.text.endswith(f"{top.id} {top.title} → {top.frees}")


def test_waiting_line_when_nothing_waits() -> None:
    line = waiting_line(_snapshot(_project("a", None, _task("T-0001"))))
    assert (line.text, line.target) == (NOTHING_WAITS, None)


def test_waiting_line_singular_project() -> None:
    snapshot = _snapshot(_project("a", None, _task("T-0001", owner="human")))
    assert "1 across 1 project " in waiting_line(snapshot).text + " "


def test_group_and_name_have_nofigure_of() -> None:
    with pytest.raises(ValueError, match="group"):
        figure_of(Order.group, Figures("a", None, 0, 0, 0))
