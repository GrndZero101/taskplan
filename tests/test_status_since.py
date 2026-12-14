"""When a task or doc entered its status (`status_since`), and the dates line that shows it."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from taskplan.models import Event, Kind, Status, Task
from taskplan.status_dates import dates_text, entered_status, status_changes
from taskplan.store import parse_events
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


def _task(**fields: object) -> Task:
    """Return T-0001, created at STAMP, with `fields`."""
    data: dict[str, object] = {"id": "T-0001", "title": "One", "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def test_a_status_change_sets_status_since_to_its_time() -> None:
    later = STAMP + timedelta(days=2)
    task = _task().updated({"status": Status.doing, "updated_at": later})
    assert task.status_since == later


def test_a_change_that_keeps_the_status_keeps_status_since() -> None:
    task = _task(status_since=STAMP).updated({"title": "Renamed", "updated_at": NOW})
    assert task.status_since == STAMP


def test_entered_status_estimates_from_the_other_dates_without_it() -> None:
    done = STAMP + timedelta(days=3)
    started = STAMP + timedelta(days=1)
    assert entered_status(_task(status=Status.done, done_at=done)) == done
    assert entered_status(_task(status=Status.doing, started_at=started)) == started
    assert entered_status(_task(status=Status.blocked, blocked_reason="wait")) == STAMP
    assert entered_status(_task(status_since=NOW)) == NOW


def test_status_changes_keep_the_last_change_of_each_target(tp: Runner, store_root: Path) -> None:
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    assert tp("start", "T-1").code == 0
    events = [json.loads(line) for line in _events(store_root).splitlines()]
    started = datetime.fromisoformat(events[-1]["ts"])
    assert status_changes(_parsed(store_root))["T-0001"] == started


def test_a_new_task_has_status_since_from_the_start(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "One").code == 0
    shown = tp("--json", "--full", "show", "T-1").data
    assert shown["status_since"] == shown["created_at"]


def test_the_first_save_fills_in_what_older_stores_lack(tp: Runner, store_root: Path) -> None:
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    assert tp("add", "Two").code == 0
    assert tp("start", "T-1").code == 0
    started = _parsed(store_root)[-1].ts
    _strip_status_since(store_root)
    assert tp("note", "T-2", "a write").code == 0
    tasks = _stored(store_root)
    assert tasks["T-0001"]["status_since"] == started.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert all("status_since" in task for task in tasks.values())
    config = (store_root / ".plan" / "config.toml").read_text(encoding="utf-8")
    assert "status-since" in config


def test_a_doc_records_when_its_status_changed(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("doc", "new", "Design", "--kind", "spec").code == 0
    assert tp("doc", "status", "d-1", "approved").code == 0
    doc = tp("--json", "doc", "show", "D-1").data
    assert doc["status_since"] is not None
    assert doc["status_since"] >= doc["created_at"]


def test_the_dates_line_names_each_date_and_how_long_the_status_has_stood() -> None:
    task = _task(
        status=Status.blocked,
        blocked_reason="wait",
        started_at=STAMP + timedelta(days=1),
        status_since=STAMP + timedelta(days=3),
        updated_at=NOW - timedelta(days=2),
    )
    assert dates_text(task, NOW) == "Created 1 Dec · Updated 2d ago · Started 2 Dec · Blocked 9d"


def test_a_todo_task_has_no_status_part_and_a_recent_update_reads_in_hours() -> None:
    task = _task(updated_at=NOW - timedelta(hours=3), status_since=STAMP)
    assert dates_text(task, NOW) == "Created 1 Dec · Updated 3h ago"


def test_a_date_in_another_year_carries_its_year() -> None:
    old = datetime(2025, 11, 4, tzinfo=UTC)
    task = _task(created_at=old, kind=Kind.task, status_since=old, updated_at=NOW)
    assert dates_text(task, NOW).startswith("Created 4 Nov 2025 · Updated just now")


def test_tp_show_prints_the_dates_line(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "One").code == 0
    assert any(line.startswith("Dates") for line in tp("show", "T-1").out.splitlines())


def _events(root: Path) -> str:
    """Return the text of the store's event log."""
    return (root / ".plan" / "events.jsonl").read_text(encoding="utf-8")


def _parsed(root: Path) -> list[Event]:
    """Return the store's events, parsed."""
    return parse_events(_events(root), root / ".plan" / "events.jsonl")


def _stored(root: Path) -> dict[str, dict[str, Any]]:
    """Return the stored tasks by id, as JSON objects."""
    text = (root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8")
    tasks = [json.loads(line) for line in text.splitlines()]
    return {task["id"]: task for task in tasks}


def _strip_status_since(root: Path) -> None:
    """Rewrite the store's tasks without `status_since`, as a store older than it was written."""
    path = root / ".plan" / "tasks.jsonl"
    lines = []
    for task in _stored(root).values():
        task.pop("status_since", None)
        lines.append(json.dumps(task, separators=(",", ":")))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
