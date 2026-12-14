"""Where Mine's cursor goes after an action, and what the action freed: plain functions."""

from datetime import UTC, datetime
from pathlib import Path

from taskplan import actions
from taskplan.models import Task
from taskplan.queue import build_queue
from taskplan.tui.advance import (
    REMOVES,
    advance_over,
    advance_to,
    freed,
    outcome_note,
    ready_ids,
    should_advance,
    verb_of,
    verified,
)
from taskplan.tui.data import ProjectSnapshot
from taskplan.tui.keys import Tab
from taskplan.tui.yours import yours_flags

STAMP = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
NOW = ["p:T-0001", "p:T-0002", "p:T-0003"]


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _project(*tasks: Task, held: frozenset[str] = frozenset()) -> ProjectSnapshot:
    """Return project `p` holding `tasks`."""
    by_id = {task.id: task for task in tasks}
    return ProjectSnapshot("p", Path("p"), by_id, build_queue(by_id, {}, "p"), held=held)


def test_advance_from_middle() -> None:
    assert advance_to(NOW, ["p:T-0001", "p:T-0003"], "p:T-0002") == "p:T-0003"


def test_advance_from_last() -> None:
    assert advance_to(NOW, ["p:T-0001", "p:T-0002"], "p:T-0003") == "p:T-0002"


def test_advance_from_only_row() -> None:
    assert advance_to(["p:T-0001"], [], "p:T-0001") is None


def test_advance_skips_a_next_row_that_went_too() -> None:
    assert advance_to(NOW, ["p:T-0001", "p:T-0004"], "p:T-0002") == "p:T-0004"
    assert advance_to(NOW, ["p:T-0001"], "p:T-0002") == "p:T-0001"


def test_advance_stays_on_a_row_still_there_or_never_there() -> None:
    assert advance_to(NOW, NOW, "p:T-0002") == "p:T-0002"
    assert advance_to(NOW, NOW, "p:T-0009") is None


def test_freed_is_the_new_ready_set() -> None:
    before = _project(
        _task("T-0001", owner="human"),
        _task("T-0002", depends_on=["T-0001"]),
        _task("T-0003", depends_on=["T-0001"]),
        _task("T-0004"),
        _task("T-0005", depends_on=["T-0001"]),
        held=frozenset({"T-0005"}),
    )
    after = _project(
        _task("T-0001", owner="human", status="done"),
        _task("T-0002", depends_on=["T-0001"]),
        _task("T-0003", depends_on=["T-0001"]),
        _task("T-0004", status="done"),
        _task("T-0005", depends_on=["T-0001"]),
        held=frozenset({"T-0005"}),
    )
    assert ready_ids(before) == frozenset({"T-0004"})
    assert ready_ids(after) == frozenset({"T-0002", "T-0003"})
    assert freed(ready_ids(before), ready_ids(after)) == ["T-0002", "T-0003"]


def test_outcome_note_one_freed() -> None:
    note = outcome_note("platform:T-0031", "done", True, ["T-0032"])  # noqa: FBT003 - the flag under test
    assert note == "✓ platform:T-0031 done · verify passed · freed T-0032 for an agent"


def test_outcome_note_caps_at_three() -> None:
    freed_ids = ["T-0032", "T-0033", "T-0034", "T-0035", "T-0036"]
    note = outcome_note("platform:T-0031", "done", True, freed_ids)  # noqa: FBT003 - the flag under test
    assert note == (
        "✓ platform:T-0031 done · verify passed · freed T-0032, T-0033, T-0034 +2 for agents"
    )
    two = outcome_note("platform:T-0031", "done", True, ["T-0032", "T-0033"])  # noqa: FBT003
    assert two.endswith("freed T-0032, T-0033 for agents")


def test_outcome_note_without_verify() -> None:
    assert outcome_note("platform:C-0001", "approved", False, []) == "✓ platform:C-0001 approved"  # noqa: FBT003
    with_freed = outcome_note("platform:C-0001", "approved", False, ["T-0002"])  # noqa: FBT003
    assert with_freed == "✓ platform:C-0001 approved · freed T-0002 for an agent"


def test_verb_names_each_request() -> None:
    assert verb_of(actions.Done("p", "T-0001")) == "done"
    assert verb_of(actions.Approve("p", "C-0001")) == "approved"
    assert verb_of(actions.Answer("p", "T-0001", 1, "yes")) == "answered Q1"
    assert verb_of(actions.Unblock("p", "T-0001")) == "unblocked"
    assert verb_of(actions.FixDependency("p", "T-0001", "T-0002")) == "fixed"
    assert verb_of(actions.AddNote("p", "T-0001", "x")) == "noted"
    assert verb_of(actions.SetPriority("p", "T-0001", 2)) == "priority 2"
    assert verb_of(actions.Focus("p", ("M-0001",))) == "focused"
    assert verb_of(actions.Unfocus("p", ("M-0001",))) == "unfocused"


def test_verified_only_after_a_verify_ran() -> None:
    checked = _task("T-0001", verify="pytest", status="done")
    bare = _task("T-0001", status="done")
    assert verified(actions.Done("p", "T-0001"), checked)
    assert verified(actions.Approve("p", "T-0001"), checked)
    assert not verified(actions.Done("p", "T-0001"), bare)
    assert not verified(actions.AddNote("p", "T-0001", "x"), checked)
    assert not verified(actions.Focus("p", ("M-0001",)), ["M-0001"])


def test_advance_only_from_mine_on_mine_after_a_removing_action() -> None:
    done = actions.Done("p", "T-0001")
    assert should_advance(Tab.mine, done, "mine", "p:T-0001")
    assert not should_advance(Tab.project, done, "mine", "p:T-0001")
    assert not should_advance(Tab.mine, done, "projects", "p:T-0001")
    assert not should_advance(None, done, "mine", "p:T-0001")
    assert not should_advance(Tab.mine, actions.AddNote("p", "T-0001", "x"), "mine", "p:T-0001")
    assert {kind.__name__ for kind in REMOVES} == {
        "Approve",
        "Done",
        "Answer",
        "Unblock",
        "FixDependency",
    }


def test_no_advance_once_the_owner_moved_off_the_acted_row() -> None:
    done = actions.Done("p", "T-0001")
    assert not should_advance(Tab.mine, done, "mine", "p:T-0005")
    assert not should_advance(Tab.mine, done, "mine", None)


def test_yours_flags_mark_the_wanted_keys() -> None:
    keys = ["#now", "p:T-0001", "#next", "p:T-0002"]
    assert yours_flags(keys, {"p:T-0001"}) == [False, True, False, False]


def test_advance_over_the_rows_shown_skips_a_hidden_one() -> None:
    shown_before = ["p:T-0001", "p:T-0003"]  # T-0002 is hidden by the find
    assert advance_over(shown_before, ["p:T-0001", "p:T-0002"], "p:T-0003", ["p:T-0001"]) == (
        "p:T-0001"
    )
    after = ["p:T-0002", "p:T-0003"]
    assert advance_over(shown_before, after, "p:T-0001", ["p:T-0003", "p:C-0001"]) == "p:T-0003"


def test_advance_over_lands_on_the_first_row_shown_when_no_now_row_is() -> None:
    assert advance_over(["p:T-0003"], ["p:T-0002"], "p:T-0003", ["p:C-0001"]) == "p:C-0001"
    assert advance_over(["p:T-0003"], [], "p:T-0003", []) is None


def test_advance_over_leaves_a_row_never_in_yours_now() -> None:
    assert advance_over(["p:T-0001"], ["p:T-0001"], "p:C-0001", ["p:T-0001"]) is None
