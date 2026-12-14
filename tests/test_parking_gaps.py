"""Paths around the parking rule, closed: reopen, replacements, the Parked milestone as a parent,
a dependency or a task to move, and how the detail pane, unlock and frees read parked work.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.frees import frees_counts
from taskplan.models import Task
from taskplan.queue import build_queue
from taskplan.tui.data import ProjectSnapshot, Snapshot
from taskplan.tui.detail_view import header_fields
from taskplan.tui.selection import Selected
from taskplan.unlock import build_unlock, summary_text
from taskplan.waits import WaitReader
from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

STAMP = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def _add(tp: Runner, *args: str) -> str:
    """Add a task with a passing verify and return its id."""
    result = tp("--json", "add", *args, "--verify", OK_CMD)
    assert result.code == 0, result.out
    return result.data["id"]


def _close(tp: Runner, task_id: str) -> None:
    """Start and finish `task_id`."""
    assert tp("start", task_id).code == 0
    assert tp("done", task_id).code == 0


def _holding(tp: Runner) -> str:
    """Park a fresh task and return the Parked milestone's id."""
    parked = tp("--json", "add", "Later", "--park").data
    return parked["parent"]


def test_reopen_refuses_to_bring_work_back_onto_a_parked_dependency(tp: Runner) -> None:
    first = _add(tp, "First")
    second = _add(tp, "Second", "--dep", first)
    _close(tp, first)
    _close(tp, second)
    assert tp("reopen", first, "--reason", "again").code == 0
    assert tp("park", first, "--reason", "later").code == 0
    result = tp("--json", "reopen", second, "--reason", "again")
    assert result.code == 1
    assert result.error["details"]["parked"] == [first]
    assert tp("--json", "show", second).data["status"] == "done"


def test_a_parked_replacement_is_refused(tp: Runner) -> None:
    old = _add(tp, "Old")
    spare = _add(tp, "Spare")
    _add(tp, "Waiting", "--dep", old)
    assert tp("park", spare, "--reason", "later").code == 0
    result = tp("--json", "cancel", old, "--reason", "moved", "--replaced-by", spare)
    assert result.code == 1
    assert "is parked" in result.error["message"]
    assert tp("--json", "show", old).data["status"] == "todo"


def test_the_parked_milestone_is_no_parent_for_unparked_work(tp: Runner) -> None:
    holding = _holding(tp)
    added = tp("--json", "add", "Sneak", "--parent", holding)
    assert added.code == 1
    assert "tp plan park" in added.error["details"]["hint"]
    loose = _add(tp, "Loose")
    moved = tp("--json", "edit", loose, "--parent", holding)
    assert moved.code == 1
    assert tp("--json", "show", loose).data.get("parent") is None


def test_the_parked_milestone_is_never_offered_nor_depended_on(
    tp: Runner, store_root: Path
) -> None:
    holding = _holding(tp)
    loose = _add(tp, "Loose")
    dep = tp("--json", "edit", loose, "--add-dep", holding)
    assert dep.code == 1
    assert "Parked milestone" in dep.error["message"]
    config = store_root / ".plan" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'require_parent = "new"\n', encoding="utf-8"
    )
    refused = tp("--json", "add", "Orphan", "--verify", OK_CMD)
    assert refused.code == 1
    assert holding not in [choice["id"] for choice in refused.error["details"]["milestones"]]


def test_the_parked_milestone_is_never_started_or_closed(tp: Runner) -> None:
    holding = _holding(tp)
    started = tp("--json", "start", holding)
    assert started.code == 1
    assert started.error["code"] == "E_TRANSITION"
    cancelled = tp("--json", "cancel", holding, "--reason", "tidy")
    assert cancelled.code == 1
    assert cancelled.error["details"]["children"] == ["T-0001"]
    assert tp("unpark", "T-0001", "--parent", _add(tp, "Ship", "--kind", "milestone")).code == 0
    assert tp("cancel", holding, "--reason", "tidy").code == 0


def test_a_parked_task_may_be_edited_but_not_moved_off(tp: Runner) -> None:
    _holding(tp)
    assert tp("edit", "T-0001", "--title", "Later still").code == 0
    assert tp("--json", "edit", "T-0001", "--no-parent").code == 1


def test_a_bulk_park_remembers_a_milestone_made_in_the_same_file(
    tp: Runner, tmp_path: Path
) -> None:
    path = tmp_path / "tasks.yaml"
    path.write_text(
        "tasks:\n"
        "  - {key: ship, title: Ship, kind: milestone}\n"
        "  - {title: Paperkey, parent: ship, park: true}\n",
        encoding="utf-8",
    )
    assert tp("add", "--from-file", str(path)).code == 0
    listed = tp("--json", "list").data
    ship = next(item["id"] for item in listed if item["title"] == "Ship")
    parked = tp("--json", "list", "--parked").data[0]
    assert tp("--json", "show", parked["id"]).data["parked"]["from_parent"] == ship


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _parked_record() -> dict[str, object]:
    """Return a parked record, as stored."""
    return {"ts": STAMP, "reason": "later"}


def test_the_detail_pane_reads_the_parked_milestone_as_parked() -> None:
    holding = _task("M-0001", kind="milestone", title="Parked", tags=["parked"])
    held = _task("T-0001", parent="M-0001", parked=_parked_record())
    by_id = {task.id: task for task in (holding, held)}
    project = ProjectSnapshot("p", Path("p"), by_id, build_queue(by_id, {}, "p"))
    snapshot = Snapshot({"p": project}, [], project.queue)
    fields = dict(header_fields(Selected("p", holding, by_id), snapshot))
    assert fields["state"] == "parked"
    assert fields["children"] == "1 parked"


def test_a_parked_task_waits_on_nothing_so_frees_nothing() -> None:
    first = _task("T-0001")
    parked = _task("T-0002", depends_on=["T-0001"], parked=_parked_record())
    counts = frees_counts({task.id: task for task in (first, parked)})
    assert counts["T-0001"] == 0


def test_unlock_calls_a_parked_task_parked() -> None:
    parked = _task("T-0001", parked=_parked_record())
    reader = WaitReader({}.__getitem__)
    tree = build_unlock("p:T-0001", {"p": {parked.id: parked}}, reader)
    assert tree.root.label == "parked"
    assert summary_text(tree).startswith("left: 1 parked")
