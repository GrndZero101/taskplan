"""M4: `tp task next` picks the single highest-priority ready task, or exits 3."""

from pathlib import Path

from tests.helpers import Runner


def _next_id(tp: Runner, *args: str) -> str:
    return tp("--json", "next", *args).data["id"]


def test_priority_wins_then_id(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Low", "--priority", "3")
    tp("add", "Normal")
    tp("add", "Urgent", "--priority", "0")
    tp("add", "Also urgent", "--priority", "0")
    assert _next_id(tp) == "T-0003"


def test_unfinished_dependencies_are_not_ready(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "First", "--priority", "3", "--kind", "chore")
    tp("add", "Second", "--priority", "0", "--dep", "T-0001")
    assert _next_id(tp) == "T-0001"
    tp("start", "T-0001")
    tp("done", "T-0001")
    assert _next_id(tp) == "T-0002"


def test_doing_blocked_and_closed_tasks_are_not_ready(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Doing")
    tp("add", "Blocked")
    tp("add", "Cancelled")
    tp("add", "Ready", "--priority", "3")
    tp("start", "T-0001")
    tp("block", "T-0002", "--reason", "x")
    tp("cancel", "T-0003", "--reason", "x")
    assert _next_id(tp) == "T-0004"


def test_a_milestone_is_ready_only_once_its_children_are_closed(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone", "--priority", "0", "--verify", "raise SystemExit(0)")
    tp("add", "Child", "--parent", "M-0001", "--priority", "3", "--kind", "chore")
    assert _next_id(tp) == "T-0001"
    tp("start", "T-0001")
    tp("done", "T-0001")
    assert _next_id(tp) == "M-0001"


def test_parent_filter(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Loose", "--priority", "0")
    tp("add", "M", "--kind", "milestone")
    tp("add", "Child", "--parent", "M-0001")
    assert _next_id(tp, "--parent", "M-0001") == "T-0002"


def test_nothing_ready_is_exit_3_with_context(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Doing")
    tp("add", "Blocked")
    tp("start", "T-0001")
    tp("block", "T-0002", "--reason", "x")
    result = tp("--json", "next")
    assert result.code == 3
    assert result.error["code"] == "E_EMPTY"
    assert result.error["details"]["doing"] == ["T-0001"]
    assert result.error["details"]["blocked"] == ["T-0002"]


def test_an_empty_store_has_nothing_next(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("next").code == 3
