"""`tp plan park` and `tp plan unpark`: the rule that no open task depends on a parked one, and the moves.

Ids in these tests: M-0001 is the milestone the work lives in, made first; the Parked milestone
is created on the first park and takes the next milestone id, M-0002.
"""

from pathlib import Path
from typing import Any

import pytest

from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")


def _mode(root: Path, mode: str) -> None:
    """Set the project's `require_parent` to `mode`."""
    config = root / ".plan" / "config.toml"
    lines = [
        line
        for line in config.read_text(encoding="utf-8").splitlines()
        if not line.startswith("require_parent")
    ]
    lines.append(f'require_parent = "{mode}"')
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _plan(tp: Runner, *deps: tuple[str, str]) -> None:
    """Add M-0001 holding T-0001..T-0003; each `(task, dependency)` pair adds a dependency."""
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    for title in ("One", "Two", "Three"):
        assert tp("add", title, "--parent", "M-0001", "--verify", OK_CMD).code == 0
    for task_id, dep in deps:
        assert tp("edit", task_id, "--add-dep", dep).code == 0


def _show(tp: Runner, task_id: str) -> dict[str, Any]:
    """Return the task as `tp task show` reports it."""
    return tp("--json", "show", task_id).data


def test_park_moves_the_task_under_the_parked_milestone(tp: Runner) -> None:
    _plan(tp)
    parked = tp("--json", "--full", "park", "T-0002", "--reason", "after launch").data
    assert parked["parent"] == "M-0002"
    assert parked["status"] == "todo"
    assert parked["parked"]["reason"] == "after launch"
    assert parked["parked"]["from_parent"] == "M-0001"
    assert parked["notes"][-1]["text"] == "parked: after launch"
    assert parked["parked_dependents"] == []
    holding = _show(tp, "M-0002")
    assert (holding["title"], holding["tags"]) == ("Parked", ["parked"])


def test_a_parked_task_is_never_next_and_the_milestone_can_close(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0002", "--reason", "later")
    tp("park", "T-0003", "--reason", "later")
    assert tp("--json", "next").data["id"] == "T-0001"
    tp("start", "T-0001")
    assert tp("done", "T-0001").code == 0
    assert tp("--json", "next").data["id"] == "M-0001"
    assert tp("done", "M-0001", "--skip-verify", "--reason", "nothing to run").code == 0
    assert tp("--json", "next").code == 3


def test_park_needs_a_reason(tp: Runner) -> None:
    _plan(tp)
    refused = tp("--json", "park", "T-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"


@pytest.mark.parametrize("target", ["M-0001", "C-0001", "T-0003"])
def test_park_refuses_what_cannot_be_parked(tp: Runner, target: str) -> None:
    _plan(tp)
    assert tp("add", "Review", "--kind", "checkpoint", "--parent", "M-0001").code == 0
    tp("cancel", "T-0003", "--reason", "dropped")
    refused = tp("--json", "park", target, "--reason", "later")
    assert refused.code == 1
    assert refused.error["code"] == "E_TRANSITION"


def test_park_refuses_a_parked_task(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    refused = tp("--json", "park", "T-0001", "--reason", "again")
    assert refused.error["code"] == "E_TRANSITION"
    assert "tp plan unpark T-0001" in refused.error["details"]["hint"]


def test_park_refuses_while_open_work_depends_on_it(tp: Runner) -> None:
    _plan(tp, ("T-0002", "T-0001"), ("T-0003", "T-0002"))
    refused = tp("--json", "park", "T-0001", "--reason", "later")
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    assert refused.error["details"]["dependents"] == ["T-0002", "T-0003"]
    assert "tp task edit T-0002 --rm-dep T-0001" in refused.error["details"]["hint"]
    assert _show(tp, "T-0001").get("parked") is None


def test_park_with_dependents_parks_the_chain(tp: Runner) -> None:
    _plan(tp, ("T-0002", "T-0001"), ("T-0003", "T-0002"))
    data = tp("--json", "park", "T-0001", "--reason", "later", "--with-dependents").data
    assert data["parked_dependents"] == ["T-0002", "T-0003"]
    third = _show(tp, "T-0003")
    assert third["parked"]["reason"] == "parked with T-0001: later"
    assert third["parent"] == "M-0002"


def test_park_with_dependents_writes_nothing_when_one_cannot_be_parked(tp: Runner) -> None:
    _plan(tp)
    assert tp("add", "Review", "--kind", "checkpoint", "--dep", "T-0001").code == 0
    refused = tp("--json", "park", "T-0001", "--reason", "later", "--with-dependents")
    assert refused.error["code"] == "E_TRANSITION"
    assert _show(tp, "T-0001").get("parked") is None


def test_park_takes_a_doing_or_blocked_task_back_to_todo(tp: Runner) -> None:
    _plan(tp)
    tp("start", "T-0001")
    tp("block", "T-0002", "--reason", "waiting")
    assert tp("--json", "park", "T-0001", "--reason", "later").data["status"] == "todo"
    blocked = tp("--json", "--full", "park", "T-0002", "--reason", "later").data
    assert (blocked["status"], blocked["blocked_reason"]) == ("todo", None)


@pytest.mark.parametrize(
    "command",
    [("start",), ("done",), ("block", "--reason", "x"), ("unblock",)],
)
def test_status_changes_refuse_a_parked_task(tp: Runner, command: tuple[str, ...]) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    verb, *rest = command
    refused = tp("--json", verb, "T-0001", *rest)
    assert refused.error["code"] == "E_TRANSITION"
    assert "tp plan unpark T-0001" in refused.error["details"]["hint"]


def test_cancel_of_a_parked_task_clears_the_record(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    cancelled = tp("--json", "--full", "cancel", "T-0001", "--reason", "never").data
    assert cancelled["status"] == "cancelled"
    assert cancelled.get("parked") is None
    assert cancelled["parent"] == "M-0002"


def test_unpark_goes_back_where_it_came_from(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    data = tp("--json", "--full", "unpark", "T-0001").data
    assert data["parent"] == "M-0001"
    assert data.get("parked") is None
    assert data["notes"][-1]["text"] == "unparked"
    assert tp("--json", "next").data["id"] == "T-0001"


def test_unpark_takes_a_parent_or_the_inbox(tp: Runner) -> None:
    _plan(tp)
    assert tp("add", "Later", "--kind", "milestone").code == 0
    tp("park", "T-0001", "--reason", "later")
    tp("park", "T-0002", "--reason", "later")
    moved = tp("--json", "--full", "unpark", "T-0001", "--parent", "M-0002").data
    assert moved["parent"] == "M-0002"
    inboxed = tp("--json", "--full", "unpark", "T-0002", "--inbox").data
    assert _show(tp, inboxed["parent"])["tags"] == ["inbox"]


def test_unpark_refuses_the_parked_milestone_and_both_targets(tp: Runner) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    assert tp("--json", "unpark", "T-0001", "--parent", "M-0002").error["code"] == "E_USAGE"
    both = tp("--json", "unpark", "T-0001", "--parent", "M-0001", "--inbox")
    assert both.error["code"] == "E_USAGE"


def test_unpark_refuses_a_task_that_is_not_parked(tp: Runner) -> None:
    _plan(tp)
    assert tp("--json", "unpark", "T-0001").error["code"] == "E_TRANSITION"


def test_unpark_with_no_milestone_to_go_back_to(tp: Runner, store_root: Path) -> None:
    _plan(tp)
    tp("park", "T-0001", "--reason", "later")
    tp("start", "T-0002")
    tp("done", "T-0002")
    tp("park", "T-0003", "--reason", "later")
    assert tp("done", "M-0001", "--skip-verify", "--reason", "nothing to run").code == 0
    _mode(store_root, "new")
    refused = tp("--json", "unpark", "T-0001")
    assert refused.error["code"] == "E_VALIDATION"
    assert "--parent" in refused.error["details"]["hint"]
    _mode(store_root, "off")
    assert tp("--json", "--full", "unpark", "T-0001").data["parent"] is None


def test_unpark_refuses_parked_dependencies_unless_asked(tp: Runner) -> None:
    _plan(tp, ("T-0002", "T-0001"), ("T-0003", "T-0002"))
    tp("park", "T-0001", "--reason", "later", "--with-dependents")
    refused = tp("--json", "unpark", "T-0003")
    assert refused.error["code"] == "E_VALIDATION"
    assert refused.error["details"]["dependencies"] == ["T-0001", "T-0002"]
    data = tp("--json", "unpark", "T-0003", "--with-dependencies").data
    assert data["unparked_dependencies"] == ["T-0001", "T-0002"]
    assert {_show(tp, task_id)["parent"] for task_id in ("T-0001", "T-0002")} == {"M-0001"}
