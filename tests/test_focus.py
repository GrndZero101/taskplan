"""Focus on milestones, and how much a focused milestone has grown since."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from taskplan.hooks import session_brief
from taskplan.models import Event, Kind, Task
from taskplan.queries import ready_tasks
from taskplan.scope import Scope, scope_of
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report every command as JSON."""
    monkeypatch.setenv("TP_JSON", "1")


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; an `M-` id is a milestone."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    data.update(fields)
    return Task.model_validate(data)


def _event(minute: int, action: str, target: str, after: dict[str, Any]) -> Event:
    """Return an event `minute` minutes after STAMP."""
    ts = STAMP + timedelta(minutes=minute)
    return Event(ts=ts, actor="t", action=action, target=target, after=after)


def test_focus_and_unfocus(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M5f", "--kind", "milestone")
    assert tp("focus", "M-0001").code == 0
    assert tp("show", "M-0001").data["focus"] is True
    assert tp("focus", "M-0001").code == 0
    actions = [event["action"] for event in tp("log", "--task", "M-0001").data]
    assert actions == ["add", "focus"]
    assert tp("unfocus", "--all").code == 0
    assert "focus" not in tp("show", "M-0001").data
    assert tp("unfocus").error["code"] == "E_USAGE"


def test_focus_refusals(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M5f", "--kind", "milestone")
    tp("add", "Task", "--parent", "M-0001")
    refused = tp("focus", "T-0001").error
    assert refused["code"] == "E_USAGE"
    assert (
        refused["message"] == "focus is for milestones; T-0001's parent is the milestone to focus"
    )
    assert refused["details"]["parent"] == "M-0001"
    tp("add", "M2", "--kind", "milestone", "--verify", OK_CMD)
    assert tp("done", "M-0002").code == 0
    assert tp("focus", "M-0002").error["code"] == "E_TRANSITION"


def test_closing_clears_focus(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M5f", "--kind", "milestone", "--verify", OK_CMD)
    tp("focus", "M-0001")
    assert tp("done", "M-0001").code == 0
    assert "focus" not in tp("show", "M-0001").data
    tp("reopen", "M-0001", "--reason", "more")
    assert "focus" not in tp("show", "M-0001").data


def test_scope_counts() -> None:
    events = [
        _event(0, "add", "M-0001", {"kind": "milestone", "status": "todo"}),
        _event(0, "add", "T-0001", {"parent": "M-0001", "status": "todo"}),
        _event(0, "add", "T-0002", {"parent": "M-0001", "status": "todo"}),
        _event(0, "add", "T-0005", {"parent": None, "status": "todo"}),
        _event(1, "focus", "M-0001", {"focus": True}),
        _event(2, "edit", "T-0002", {"parent": None}),
        _event(2, "add", "T-0003", {"parent": "M-0001", "status": "todo"}),
        _event(2, "edit", "T-0005", {"parent": "M-0001"}),
    ]
    tasks = {
        "M-0001": _task("M-0001", focus=True),
        "T-0001": _task("T-0001", parent="M-0001"),
        "T-0002": _task("T-0002"),
        "T-0003": _task("T-0003", parent="M-0001"),
        "T-0005": _task("T-0005", parent="M-0001"),
    }
    focused_at = STAMP + timedelta(minutes=1)
    assert scope_of("M-0001", tasks, events) == Scope(focused_at, 2, 2)


def test_scope_unknown_without_events() -> None:
    tasks = {"M-0001": _task("M-0001", focus=True)}
    assert scope_of("M-0001", tasks, []) == Scope(None, None, None)


def test_brief_lists_focus() -> None:
    tasks = {
        "M-0001": _task("M-0001", title="M5f: Agent workbench guardrails", focus=True),
        "T-0001": _task("T-0001", parent="M-0001", status="done"),
        "T-0002": _task("T-0002", parent="M-0001"),
        "T-0003": _task("T-0003", parent="M-0001", owner="human"),
    }
    events = [_event(0, "add", task_id, {"parent": "M-0001"}) for task_id in ("T-0001", "T-0002")]
    events.append(_event(1, "focus", "M-0001", {"focus": True}))
    events.append(_event(2, "add", "T-0003", {"parent": "M-0001"}))
    brief = session_brief(tasks, events=events)
    assert "### Focus" in brief
    line = (
        "- M-0001 M5f: Agent workbench guardrails (1/3) · agent ready 1 · yours 1 · +1 since focus"
    )
    assert line in brief
    tasks["M-0001"] = tasks["M-0001"].updated({"focus": False})
    assert "### Focus" not in session_brief(tasks, events=events)


def test_features_lists_focus(tp: Runner, store_root: Path) -> None:
    del store_root
    names = {row["name"] for row in tp("features").data["features"]}
    assert {"focus", "owner"} <= names


def test_next_prefers_focused_milestone_on_equal_priority(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A", "--kind", "milestone")
    tp("add", "B", "--kind", "milestone")
    tp("add", "A work", "--parent", "M-0001")
    tp("add", "B work", "--parent", "M-0002")
    assert tp("next").data["id"] == "T-0001"
    tp("focus", "M-0002")
    assert tp("next").data["id"] == "T-0002"
    assert tp("status").data["next"] == "T-0002"


def test_ready_order_is_priority_then_focus_then_id() -> None:
    tasks = {
        "M-0001": _task("M-0001"),
        "M-0002": _task("M-0002", focus=True),
        "T-0001": _task("T-0001", parent="M-0001", priority=0),
        "T-0002": _task("T-0002", parent="M-0001", priority=1),
        "T-0003": _task("T-0003", parent="M-0002", priority=1),
        "T-0004": _task("T-0004", parent="M-0002", priority=2),
        "T-0005": _task("T-0005", priority=1),
    }
    ready = [task.id for task in ready_tasks(tasks) if task.kind is not Kind.milestone]
    assert ready == ["T-0001", "T-0003", "T-0002", "T-0005", "T-0004"]
