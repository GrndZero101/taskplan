"""Cancelled dependencies: `tp task cancel --replaced-by`, the `cancelled-dependency` warning, hints."""

from datetime import UTC, datetime
from pathlib import Path

from taskplan.graph import check_tasks
from taskplan.models import Status, Task
from taskplan.replacing import CANCELLED_DEPENDENCY, fix_text, moved_dependencies
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def test_replaced_by_is_sparse() -> None:
    assert "replaced_by" not in _task("T-0001").model_dump(mode="json")
    replaced = _task("T-0001", status=Status.cancelled, replaced_by=["T-0002"])
    dumped = replaced.model_dump(mode="json")
    assert dumped["replaced_by"] == ["T-0002"]
    assert Task.model_validate(dumped).replaced_by == ["T-0002"]


def test_check_reports_a_dangling_replacement() -> None:
    tasks = {"T-0001": _task("T-0001", status=Status.cancelled, replaced_by=["T-0404"])}
    problems = check_tasks(tasks, set())
    assert [(item.code, item.target) for item in problems] == [("dangling-replacement", "T-0001")]


def test_show_lists_the_replacements(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Old")
    tp("add", "New")
    tp("cancel", "T-0001", "--reason", "split", "--replaced-by", "T-0002")
    assert "Replaced by" in tp("--no-json", "show", "T-0001").out


def test_moved_dependencies_in_place() -> None:
    moved = moved_dependencies(["T-1", "T-16", "T-9"], "T-16", ["T-51", "T-52"], "T-17")
    assert moved == ["T-1", "T-51", "T-52", "T-9"]


def test_moved_dependencies_skips_present_and_self() -> None:
    assert moved_dependencies(["T-16", "T-51"], "T-16", ["T-51", "T-17"], "T-17") == ["T-51"]


def _add(tp: Runner, *titles: str) -> None:
    """Add one plain task per title."""
    for title in titles:
        assert tp("add", title).code == 0


def test_cancel_replaced_moves_the_dependent(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old", "New one", "New two")
    tp("add", "Later", "--dep", "T-0001")
    result = tp(
        "--json", "--full", "cancel", "T-0001", "--reason", "split",
        "--replaced-by", "T-0002", "--replaced-by", "T-0003",
    )  # fmt: skip
    assert result.data["moved_dependents"] == ["T-0004"]
    assert result.data["replaced_by"] == ["T-0002", "T-0003"]
    later = tp("--json", "show", "T-0004").data
    assert later["depends_on"] == ["T-0002", "T-0003"]
    assert "T-0001" in later["notes"][-1]["text"]
    refused = tp("--json", "start", "T-0004")
    assert refused.error["code"] == "E_DEPS_NOT_DONE"
    assert refused.error["details"]["pending"] == ["T-0002", "T-0003"]


def test_a_closed_dependent_is_left_alone(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old", "New")
    tp("add", "Later", "--dep", "T-0001")
    assert tp("cancel", "T-0003", "--reason", "not needed").code == 0
    result = tp("--json", "cancel", "T-0001", "--reason", "split", "--replaced-by", "T-0002")
    assert "moved_dependents" not in result.data  # the ack drops an empty extra
    assert tp("--json", "show", "T-0003").data["depends_on"] == ["T-0001"]


def test_a_cycle_refuses_the_whole_cancel(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old", "New")
    tp("add", "Later", "--dep", "T-0001")
    assert tp("edit", "T-0002", "--add-dep", "T-0003").code == 0
    result = tp("--json", "cancel", "T-0001", "--reason", "split", "--replaced-by", "T-0002")
    assert result.code == 1
    assert result.error["code"] == "E_VALIDATION"
    assert tp("--json", "show", "T-0001").data["status"] == "todo"


def test_bad_replacements_are_refused(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old", "Gone")
    tp("cancel", "T-0002", "--reason", "dropped")
    for replacement in ("T-0001", "T-0099", "T-0002"):
        result = tp("--json", "cancel", "T-0001", "--reason", "x", "--replaced-by", replacement)
        assert result.code == 1, replacement
        assert result.error["code"] == "E_USAGE", replacement
    assert tp("--json", "show", "T-0001").data["status"] == "todo"


def test_plain_cancel_lists_dependents_and_warns(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old")
    tp("add", "Later", "--dep", "T-0001")
    result = tp("--json", "cancel", "T-0001", "--reason", "dropped")
    assert result.data["dependents"] == ["T-0002"]
    [warning] = result.data["warnings"]
    assert warning["code"] == CANCELLED_DEPENDENCY
    assert "tp task edit T-0002 --rm-dep T-0001" in warning["message"]


def test_cancel_with_no_dependents_has_no_key(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old")
    data = tp("--json", "cancel", "T-0001", "--reason", "dropped").data
    assert "dependents" not in data
    assert "warnings" not in data


def test_check_warns_on_a_cancelled_dependency(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old")
    tp("add", "Later", "--dep", "T-0001")
    tp("cancel", "T-0001", "--reason", "dropped")
    result = tp("--json", "check")
    assert result.code == 0
    targets = [(item["code"], item["target"]) for item in result.data["warnings"]]
    assert targets == [(CANCELLED_DEPENDENCY, "T-0002")]


def test_fix_text_uses_the_replacements() -> None:
    cancelled = _task("T-0001", status=Status.cancelled, replaced_by=["T-0003"])
    assert "--add-dep T-0003" in fix_text("T-0002", cancelled)


def _cancelled_dependency_store(tp: Runner) -> None:
    """Add T-0001, a dependent T-0002 with a verify command, then cancel T-0001."""
    _add(tp, "Old")
    tp("add", "Later", "--dep", "T-0001", "--verify", OK_CMD)
    tp("cancel", "T-0001", "--reason", "dropped")


def test_start_hint_names_the_fix(tp: Runner, store_root: Path) -> None:
    del store_root
    _cancelled_dependency_store(tp)
    error = tp("--json", "start", "T-0002").error
    assert error["code"] == "E_DEPS_NOT_DONE"
    assert error["details"]["cancelled"] == ["T-0001"]
    hint = error["details"]["hint"]
    assert "tp task edit T-0002 --rm-dep T-0001" in hint
    assert "--force" not in hint


def test_done_hint_names_the_fix(tp: Runner, store_root: Path) -> None:
    del store_root
    _cancelled_dependency_store(tp)
    error = tp("--json", "done", "T-0002", "--force-start").error
    assert error["code"] == "E_DEPS_NOT_DONE"
    assert error["details"]["cancelled"] == ["T-0001"]
    assert "tp task edit T-0002 --rm-dep T-0001" in error["details"]["hint"]


def test_open_dependency_keeps_the_old_hint(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old")
    tp("add", "Later", "--dep", "T-0001")
    error = tp("--json", "start", "T-0002").error
    assert "cancelled" not in error["details"]
    assert "--rm-dep" not in error["details"]["hint"]


def test_a_replacement_that_depended_on_the_old_task_only_drops_it() -> None:
    assert moved_dependencies(["T-1", "T-16"], "T-16", ["T-51", "T-52"], "T-51") == ["T-1"]


def test_split_pieces_stay_peers(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old")
    tp("add", "Piece one", "--dep", "T-0001")
    tp("add", "Piece two", "--dep", "T-0001")
    result = tp(
        "--json", "cancel", "T-0001", "--reason", "split",
        "--replaced-by", "T-0002", "--replaced-by", "T-0003",
    )  # fmt: skip
    assert result.code == 0
    # Lean output omits an empty list.
    assert tp("--json", "show", "T-0002").data.get("depends_on", []) == []
    assert tp("--json", "show", "T-0003").data.get("depends_on", []) == []


def test_text_output_names_each_moved_dependent(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Old", "New")
    tp("add", "Later", "--dep", "T-0001")
    out = tp("--no-json", "cancel", "T-0001", "--reason", "split", "--replaced-by", "T-0002").out
    assert "T-0003 now depends on T-0002" in out
