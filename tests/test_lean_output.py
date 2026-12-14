"""Lean JSON by default, and `--full` (or `TP_FULL=1`) for exactly what 0.9.0 printed.

A lean task object drops each field that is null, an empty string, an empty list or an empty
mapping, but always keeps `id`, `title`, `kind` and `status`, and keeps `false` and `0`. It is what
`show`, `next`, `brief`, `tree` and `mine` print; human and `--quiet` output, and `tp store log`, are
the same either way.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from taskplan.argv import hoist_global_flags
from taskplan.commands.args import lean_fields, lean_task_data, task_ack, task_data
from taskplan.config import GlobalOptions, env_var, load_settings
from taskplan.models import Status, Task
from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

ALWAYS = ("id", "title", "kind", "status")
EMPTY_TASK_FIELDS = ("parent", "depends_on", "description", "docs", "files", "notes", "meta")
CREATED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _task(task_id: str, title: str, **fields: Any) -> Task:
    """Return a task created and updated at a fixed instant."""
    return Task(id=task_id, title=title, created_at=CREATED, updated_at=CREATED, **fields)


def _stored(root: Path, task_id: str) -> Task:
    """Return the task `task_id` as the store holds it."""
    tasks = {task.id: task for task in Store.at(root).load_tasks()}
    return tasks[task_id]


def _assert_lean(data: dict[str, Any]) -> None:
    """Fail unless `data` holds the four kept fields and no null or empty value."""
    for name in ALWAYS:
        assert name in data, f"{name} is always kept"
    for name, value in data.items():
        assert value is not None, f"{name} is null"
        assert value not in ("", [], {}), f"{name} is empty"


# --- the lean object ---------------------------------------------------------------------------


def test_a_new_task_keeps_only_what_it_holds() -> None:
    task = _task("T-0001", "Write the parser")
    lean = lean_task_data(task)
    assert lean == {
        "id": "T-0001",
        "title": "Write the parser",
        "kind": "task",
        "status": "todo",
        "priority": 2,
        "created_at": "2026-12-01T09:00:00Z",
        "updated_at": "2026-12-01T09:00:00Z",
    }


def test_lean_drops_null_and_empty_values_but_keeps_false_and_zero() -> None:
    data = {
        "id": "T-0001",
        "title": "t",
        "kind": "task",
        "status": "todo",
        "none": None,
        "text": "",
        "items": [],
        "mapping": {},
        "flag": False,
        "count": 0,
        "ratio": 0.0,
        "words": "x",
    }
    assert lean_fields(data) == {
        "id": "T-0001",
        "title": "t",
        "kind": "task",
        "status": "todo",
        "flag": False,
        "count": 0,
        "ratio": 0.0,
        "words": "x",
    }


def test_lean_keeps_the_four_identifying_fields_whatever_they_hold() -> None:
    data = {"id": "", "title": None, "kind": [], "status": {}, "other": None}
    assert lean_fields(data) == {"id": "", "title": None, "kind": [], "status": {}}


def test_lean_trims_only_the_top_level() -> None:
    task = _task("T-0001", "t", meta={"tokens": 0, "empty": ""})
    assert lean_task_data(task)["meta"] == {"tokens": 0, "empty": ""}


def test_lean_leaves_the_full_object_untouched() -> None:
    task = _task("T-0001", "t")
    full = task_data(task)
    before = dict(full)
    lean_fields(full)
    assert full == before


def test_task_ack_is_id_status_and_title_plus_the_extras() -> None:
    task = _task("T-0012", "Session model", status=Status.doing, description="long")
    assert task_ack(task) == {"id": "T-0012", "status": "doing", "title": "Session model"}
    ack = task_ack(task, plan_commit="abc1234", warnings=[])
    assert ack == {
        "id": "T-0012",
        "status": "doing",
        "title": "Session model",
        "plan_commit": "abc1234",
        "warnings": [],
    }


# --- the setting -------------------------------------------------------------------------------


def test_full_is_off_by_default_and_follows_variable_then_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert load_settings(GlobalOptions()).full is False
    monkeypatch.setenv(env_var("full"), "1")
    assert env_var("full") == "TP_FULL"
    assert load_settings(GlobalOptions()).full is True
    assert load_settings(GlobalOptions(full=False)).full is False
    assert load_settings(GlobalOptions(), foreign=True).full is True


def test_full_is_hoisted_from_anywhere_on_the_line() -> None:
    assert hoist_global_flags(["show", "T-0001", "--full"]) == ["--full", "show", "T-0001"]
    assert hoist_global_flags(["show", "--no-full"]) == ["--no-full", "show"]
    assert hoist_global_flags(["add", "--", "--full"]) == ["add", "--", "--full"]


# --- show --------------------------------------------------------------------------------------


def test_show_json_is_lean(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Write the parser").code == 0
    data = tp("show", "T-0001", "--json").data
    _assert_lean(data)
    for name in EMPTY_TASK_FIELDS:
        assert name not in data
    assert data["ready"] is True


def test_show_json_keeps_false_and_zero(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "First", "--priority", "0").code == 0
    assert tp("add", "Second", "--dep", "T-0001").code == 0
    first = tp("show", "T-0001", "--json").data
    assert first["priority"] == 0
    second = tp("show", "T-0002", "--json").data
    assert second["ready"] is False
    assert second["waiting_on"] == ["T-0001"]
    assert second["depends_on"] == ["T-0001"]


@pytest.mark.parametrize(
    "args",
    [
        ("--full", "show", "T-0001", "--json"),
        ("show", "T-0001", "--json", "--full"),
        ("show", "--full", "T-0001", "--json"),
    ],
)
def test_full_show_prints_the_whole_object(
    tp: Runner, store_root: Path, args: tuple[str, ...]
) -> None:
    assert tp("add", "Write the parser", "--verify", OK_CMD).code == 0
    expected = task_data(_stored(store_root, "T-0001"))
    expected |= {"ready": True, "waiting_on": [], "children": []}
    assert tp(*args).data == expected


def test_tp_full_variable_prints_the_whole_object(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tp("add", "Write the parser").code == 0
    monkeypatch.setenv("TP_FULL", "1")
    data = tp("show", "T-0001", "--json").data
    assert data == task_data(_stored(store_root, "T-0001")) | {
        "ready": True,
        "waiting_on": [],
        "children": [],
    }


def test_no_full_flag_outranks_the_variable(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    assert tp("add", "Write the parser").code == 0
    monkeypatch.setenv("TP_FULL", "1")
    _assert_lean(tp("show", "T-0001", "--json", "--no-full").data)


@pytest.mark.parametrize(
    "args",
    [("show", "T-0001"), ("show", "T-0001", "--quiet"), ("next",), ("next", "--quiet")],
)
def test_human_and_quiet_output_are_the_same_either_way(
    tp: Runner, store_root: Path, args: tuple[str, ...]
) -> None:
    del store_root
    assert tp("add", "Write the parser", "--desc", "Some text").code == 0
    assert tp(*args).out == tp(*args, "--full").out


# --- next, brief, tree, mine -------------------------------------------------------------------


def test_next_json_is_lean_and_full_is_whole(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    _assert_lean(tp("next", "--json").data)
    expected = task_data(_stored(store_root, "T-0001"))
    expected |= {"ready": True, "waiting_on": [], "children": []}
    assert tp("next", "--json", "--full").data == expected


def test_brief_task_is_lean_and_full_is_whole(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    lean = tp("brief", "T-0001", "--json").data
    _assert_lean(lean["task"])
    full = tp("brief", "T-0001", "--json", "--full").data
    assert full["task"] == task_data(_stored(store_root, "T-0001"))
    assert {**lean, "task": None} == {**full, "task": None}


def test_tree_rows_are_lean_and_full_is_whole(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Ship it", "--kind", "milestone").code == 0
    assert tp("add", "Write the parser", "--parent", "M-0001", "--priority", "0").code == 0
    assert tp("add", "Loose end").code == 0
    lean = tp("tree", "--json").data
    full = tp("tree", "--json", "--full").data
    milestone = lean["milestones"][0]
    assert "scope" not in milestone
    assert milestone["focus"] is False
    assert "gates" not in milestone
    row = milestone["children"][0]
    _assert_lean(row)
    assert row["priority"] == 0
    _assert_lean(lean["unparented"][0])
    full_milestone = full["milestones"][0]
    assert full_milestone["scope"] is None
    assert full_milestone["gates"] == []
    assert full_milestone["children"][0]["blocked_reason"] is None
    assert full_milestone["children"][0]["waits_on"] == []
    assert lean["progress"] == full["progress"]


def test_mine_items_are_lean_and_full_is_whole(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Pick a vendor", "--owner", "human").code == 0
    lean = tp("mine", "--json").data
    full = tp("mine", "--json", "--full").data
    item = lean["now"][0]
    assert item["id"] == "T-0001"
    assert item["frees"] == 0
    for name in ("project", "milestone", "time", "frontier", "label"):
        assert name not in item
        assert full["now"][0][name] is None
    assert lean["decisions_waiting"] == full["decisions_waiting"]
    assert lean["coming_up"] == full["coming_up"] == []


# --- what does not change ----------------------------------------------------------------------


def test_log_json_is_the_same_either_way(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Write the parser").code == 0
    lean = tp("log", "--json").data
    assert lean == tp("log", "--json", "--full").data
    assert lean[0]["before"] is None
