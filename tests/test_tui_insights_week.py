"""The insights panel's figures in time: what this week closed and added, and what is stuck."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from taskplan.models import Status, Task
from taskplan.queue import build_queue
from taskplan.tui.data import ProjectSnapshot, Snapshot
from taskplan.tui.insights import build_insights
from taskplan.tui.insights_text import stuck_line, week_line
from taskplan.tui.insights_week import StuckItem, Week, stuck_of, week_of
from taskplan.tui.sorting import ProjectsShow

NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)
LONG_AGO = NOW - timedelta(days=60)


def _days(count: float) -> datetime:
    """Return the time `count` days before `NOW`."""
    return NOW - timedelta(days=count)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task created long ago, with `fields` over it."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": LONG_AGO}
    data["updated_at"] = LONG_AGO
    data.update(fields)
    return Task.model_validate(data)


def _project(name: str, *tasks: Task) -> ProjectSnapshot:
    """Return project `name` holding `tasks`."""
    by_id = {task.id: task for task in tasks}
    return ProjectSnapshot(name, Path(name), by_id, build_queue(by_id, {}, name))


def _snapshot(*projects: ProjectSnapshot) -> Snapshot:
    """Return a snapshot of `projects`."""
    queue = build_queue({}, {}, None)
    return Snapshot({project.name: project for project in projects}, [], queue)


def test_this_week_counts_work_done_and_created_in_the_seven_days_before_the_clock() -> None:
    done = {"status": "done", "started_at": _days(9)}
    project = _project(
        "api",
        _task("T-0001", **done, done_at=_days(2)),
        _task("T-0002", **done, done_at=_days(8)),
        _task("T-0003", created_at=_days(6.9)),
        _task("T-0004", created_at=_days(7.1)),
        _task("M-0001", kind="milestone", status="done", done_at=_days(1), created_at=_days(1)),
    )
    assert week_of([project], NOW) == Week(closed=1, added=1)


def test_a_quiet_week_has_no_figure() -> None:
    assert week_of([_project("api", _task("T-0001"))], NOW) is None


def test_stuck_lists_doing_past_seven_days_and_blocked_past_fourteen_longest_first() -> None:
    project = _project(
        "api",
        _task("T-0001", status="doing", status_since=_days(8)),
        _task("T-0002", status="doing", status_since=_days(6)),
        _task("T-0003", status="blocked", blocked_reason="x", status_since=_days(20)),
        _task("T-0004", status="blocked", blocked_reason="x", status_since=_days(13)),
        _task("T-0005", status="todo", status_since=_days(40)),
    )
    assert stuck_of([project], NOW) == [
        StuckItem("api:T-0003", "T-0003", Status.blocked, timedelta(days=20)),
        StuckItem("api:T-0001", "T-0001", Status.doing, timedelta(days=8)),
    ]


def test_stuck_lists_at_most_five_across_projects() -> None:
    first = _project(
        "api",
        *(_task(f"T-000{n}", status="doing", status_since=_days(10 + n)) for n in range(1, 5)),
    )
    second = _project(
        "web",
        *(_task(f"T-000{n}", status="doing", status_since=_days(20 + n)) for n in range(1, 4)),
    )
    stuck = stuck_of([first, second], NOW)
    assert [item.id for item in stuck] == [
        "web:T-0003",
        "web:T-0002",
        "web:T-0001",
        "api:T-0004",
        "api:T-0003",
    ]


def test_a_task_without_status_since_is_aged_from_when_it_started() -> None:
    project = _project("api", _task("T-0001", status="doing", started_at=_days(9)))
    assert [item.age for item in stuck_of([project], NOW)] == [timedelta(days=9)]


def test_the_panel_measures_week_and_stuck_to_the_clock_it_is_given() -> None:
    project = _project(
        "api",
        _task("T-0001", status="done", done_at=_days(1)),
        _task("T-0002", status="blocked", blocked_reason="x", status_since=_days(15)),
    )
    insights = build_insights(_snapshot(project), ProjectsShow.tracked, NOW)
    assert insights.week == Week(closed=1, added=0)
    assert [item.id for item in insights.stuck] == ["api:T-0002"]


def test_a_quiet_week_and_nothing_stuck_leave_both_sections_out() -> None:
    insights = build_insights(
        _snapshot(_project("api", _task("T-0001"))), ProjectsShow.tracked, NOW
    )
    assert insights.week is None
    assert insights.stuck == []


def test_the_lines_read_as_counts_and_as_status_with_age() -> None:
    assert week_line(Week(closed=12, added=30)).plain == "  12 closed · 30 added"
    item = StuckItem("api:T-0007", "Rotate the key", Status.blocked, timedelta(days=20, hours=3))
    assert stuck_line(item).plain == "  api:T-0007  Rotate the key  · blocked 20d"
