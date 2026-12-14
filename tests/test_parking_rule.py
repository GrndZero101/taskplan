"""The rule that no open task depends on a parked one, kept by `tp task add`, `tp task edit` and `tp store check`.

Ids: M-0001 is the milestone made first; the Parked milestone takes the next milestone id.
"""

import json
from pathlib import Path

import pytest

from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")


def _plan(tp: Runner) -> None:
    """Add M-0001 holding T-0001 and T-0002, then park T-0001 (the Parked milestone is M-0002)."""
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    for title in ("One", "Two"):
        assert tp("add", title, "--parent", "M-0001", "--verify", OK_CMD).code == 0
    assert tp("park", "T-0001", "--reason", "later").code == 0


def test_add_refuses_a_parked_dependency(tp: Runner) -> None:
    _plan(tp)
    refused = tp("--json", "add", "Three", "--dep", "T-0001", "--verify", OK_CMD)
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    assert refused.error["details"]["parked"] == ["T-0001"]
    assert "tp plan unpark T-0001" in refused.error["details"]["hint"]


def test_edit_refuses_a_parked_dependency(tp: Runner) -> None:
    _plan(tp)
    refused = tp("--json", "edit", "T-0002", "--add-dep", "T-0001")
    assert refused.error["code"] == "E_VALIDATION"


def test_a_parked_task_may_depend_on_a_parked_one(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0002", "--reason", "later")
    assert tp("edit", "T-0002", "--add-dep", "T-0001").code == 0


def test_add_park_creates_it_parked_and_remembers_the_parent(tp: Runner) -> None:
    _plan(tp)
    data = tp(
        "--json", "--full", "add", "Paperkey", "--park", "--parent", "M-0001", "--owner", "human"
    ).data
    assert data["parent"] == "M-0002"
    assert data["parked"]["from_parent"] == "M-0001"
    assert "reason" not in data["parked"]
    assert tp("--json", "--full", "unpark", data["id"]).data["parent"] == "M-0001"


def test_add_park_may_depend_on_a_parked_task(tp: Runner) -> None:
    _plan(tp)
    assert tp("add", "Later", "--park", "--dep", "T-0001", "--verify", OK_CMD).code == 0


def test_add_park_creates_the_parked_milestone_when_there_is_none(tp: Runner) -> None:
    data = tp("--json", "--full", "add", "Idea", "--park").data
    holding = tp("--json", "show", data["parent"]).data
    assert holding["tags"] == ["parked"]
    assert data["parked"].get("from_parent") is None


def test_add_park_is_exempt_from_require_parent(tp: Runner, store_root: Path) -> None:
    config = store_root / ".plan" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text + 'require_parent = "new"\n', encoding="utf-8")
    assert tp("add", "Idea", "--park", "--verify", OK_CMD).code == 0


def test_add_park_with_inbox_is_a_usage_error(tp: Runner) -> None:
    refused = tp("--json", "add", "Idea", "--park", "--inbox")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"


def test_a_bulk_item_may_ask_to_be_parked(tp: Runner, tmp_path: Path) -> None:
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    items = [
        {"key": "one", "title": "One", "parent": "M-0001", "verify": OK_CMD},
        {"title": "Later", "parent": "M-0001", "park": True, "depends_on": ["one"]},
    ]
    path = tmp_path / "bulk.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    created = tp("--json", "--full", "add", "--from-file", str(path)).data["created"]
    assert created[0].get("parked") is None
    assert created[1]["parked"]["from_parent"] == "M-0001"


def test_edit_refuses_moving_a_parked_task(tp: Runner) -> None:
    _plan(tp)
    refused = tp("--json", "edit", "T-0001", "--parent", "M-0001")
    assert refused.error["code"] == "E_VALIDATION"
    assert "tp plan unpark T-0001 --parent" in refused.error["details"]["hint"]
    assert tp("edit", "T-0001", "--title", "Renamed").code == 0


def _hand_edit(root: Path, task_id: str, depends_on: list[str]) -> None:
    """Give `task_id` these dependencies directly in the store, as a hand edit would."""
    store = Store.at(root)
    with store.transaction("tester") as tx:
        task = tx.get(task_id)
        tx.replace(task.updated({"depends_on": depends_on}), "edit")


def test_check_reports_a_parked_dependency(tp: Runner, store_root: Path) -> None:
    _plan(tp)
    _hand_edit(store_root, "T-0002", ["T-0001"])
    result = tp("--json", "check")
    assert result.code != 0
    codes = [problem["code"] for problem in result.error["details"]["problems"]]
    assert "parked-dependency" in codes


def test_check_warns_of_a_second_parked_milestone(tp: Runner) -> None:
    _plan(tp)
    assert tp("add", "Parked", "--kind", "milestone", "--tag", "parked").code == 0
    data = tp("--json", "check").data
    codes = [warning["code"] for warning in data["warnings"]]
    assert "duplicate-parked" in codes
