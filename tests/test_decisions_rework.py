"""Overriding a decision on done work adds a rework task; on open or cancelled work it does not."""

from pathlib import Path

import pytest

from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

OPTIONS = ("--option", "Stuck first: already built", "--option", "Yours first: re-order")


def _done_with_decision(tp: Runner, parent: str | None = None) -> str:
    """Add a task (under `parent`), record a provisional decision on it, finish it; return its id."""
    where = ("--parent", parent) if parent else ()
    task_id = tp("--json", "add", "Colours", "--verify", OK_CMD, *where).data["id"]
    assert tp("ask", task_id, "Which first?", *OPTIONS, "--recommend", "a").code == 0
    assert tp("start", task_id).code == 0
    assert tp("done", task_id).code == 0
    return task_id


def _milestone(tp: Runner) -> str:
    """Add an open milestone and return its id."""
    return tp("--json", "add", "Ship", "--kind", "milestone").data["id"]


def test_overriding_done_work_adds_a_rework_task_under_its_milestone(tp: Runner) -> None:
    milestone = _milestone(tp)
    task_id = _done_with_decision(tp, milestone)
    result = tp("--json", "decide", task_id, "1", "b", "--note", "yellow first")
    assert result.code == 0, result.out
    rework_id = result.data["rework"]
    rework = tp("--json", "show", rework_id).data
    assert rework["title"] == f"Rework {task_id} for decision 1: b: Yours first"
    assert rework["parent"] == milestone
    assert rework["verify"] == OK_CMD
    assert "The work followed: a: Stuck first" in rework["description"]
    assert "Why: yellow first" in rework["description"]
    assert rework["status"] == "todo"
    notes = tp("--json", "show", task_id).data["notes"]
    assert notes[-1]["text"].endswith(f"rework in {rework_id}")


def test_settling_on_the_choice_already_in_force_adds_nothing(tp: Runner) -> None:
    task_id = _done_with_decision(tp, _milestone(tp))
    assert "rework" not in tp("--json", "decide", task_id, "1", "--recommended").data


def test_a_custom_answer_always_reworks(tp: Runner) -> None:
    task_id = _done_with_decision(tp, _milestone(tp))
    assert tp("--json", "answer", task_id, "1", "drop the colours").data["rework"] is not None


def test_a_second_override_compares_against_the_first(tp: Runner) -> None:
    task_id = _done_with_decision(tp, _milestone(tp))
    assert tp("--json", "decide", task_id, "1", "b").data["rework"] is not None
    assert "rework" not in tp("--json", "decide", task_id, "1", "b").data


def test_without_an_open_milestone_the_rework_goes_to_the_inbox(tp: Runner) -> None:
    task_id = _done_with_decision(tp)
    rework_id = tp("--json", "decide", task_id, "1", "b").data["rework"]
    parent = tp("--json", "show", rework_id).data["parent"]
    assert tp("--json", "show", parent).data["tags"] == ["inbox"]


def test_an_open_item_is_noted_not_reworked(tp: Runner) -> None:
    task_id = tp("--json", "add", "Colours", "--verify", OK_CMD).data["id"]
    assert tp("ask", task_id, "Which first?", *OPTIONS, "--recommend", "a").code == 0
    assert "rework" not in tp("--json", "decide", task_id, "1", "b").data
    notes = tp("--json", "show", task_id).data["notes"]
    assert notes[-1]["text"] == "decision 1 settled via owner: b: Yours first"


def test_a_cancelled_item_is_not_reworked(tp: Runner) -> None:
    task_id = tp("--json", "add", "Colours", "--verify", OK_CMD).data["id"]
    assert tp("ask", task_id, "Which first?", *OPTIONS, "--recommend", "a").code == 0
    assert tp("cancel", task_id, "--reason", "dropped").code == 0
    assert "rework" not in tp("--json", "decide", task_id, "1", "b").data


def test_require_parent_all_still_accepts_the_rework(tp: Runner, store_root: Path) -> None:
    task_id = _done_with_decision(tp, _milestone(tp))
    config = store_root / ".plan" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'require_parent = "all"\n', encoding="utf-8"
    )
    assert tp("--json", "decide", task_id, "1", "b").data["rework"] is not None
    assert tp("check").code == 0
