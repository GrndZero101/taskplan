"""Which request each TUI key builds for the selected task, or why it does not apply."""

from datetime import UTC, datetime

from taskplan.actions import (
    AddNote,
    Answer,
    Approve,
    Done,
    FixDependency,
    Focus,
    Open,
    SetPriority,
    Unblock,
    Unfocus,
)
from taskplan.launching import Target
from taskplan.models import Task
from taskplan.tui import selection
from taskplan.tui.selection import Selected

STAMP = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _sel(task: Task, *others: Task) -> Selected:
    """Return `task` selected in project `p`, beside `others`."""
    tasks = {one.id: one for one in (task, *others)}
    return Selected("p", task, tasks)


def test_approve_only_a_checkpoint_awaiting_approval() -> None:
    checkpoint = _task("C-0001", kind="checkpoint")
    assert selection.approve(_sel(checkpoint)) == Approve("p", "C-0001")
    assert isinstance(selection.approve(_sel(_task("T-0001"))), str)


def test_done_only_the_owners_own_task() -> None:
    mine = _task("T-0001", owner="human")
    assert selection.done(_sel(mine)) == Done("p", "T-0001", force_start=True)
    doing = _task("T-0002", owner="human", status="doing")
    assert selection.done(_sel(doing)) == Done("p", "T-0002")
    assert isinstance(selection.done(_sel(_task("T-0003"))), str)
    assert isinstance(selection.done(_sel(_task("C-0001", kind="checkpoint"))), str)


def test_answer_needs_an_open_question() -> None:
    asked = {"n": 1, "ts": STAMP, "actor": "agent", "text": "Docker?", "answer": "no"}
    open_one = {"n": 2, "ts": STAMP, "actor": "agent", "text": "Podman?"}
    task = _task("T-0001", questions=[asked, open_one])
    assert selection.answers(_sel(task)) == [Answer("p", "T-0001", 2, "")]
    assert isinstance(selection.answers(_sel(_task("T-0002"))), str)


def test_unblock_only_blocked() -> None:
    blocked = _task("T-0001", status="blocked", blocked_reason="waiting")
    assert selection.unblock(_sel(blocked)) == Unblock("p", "T-0001")
    assert isinstance(selection.unblock(_sel(_task("T-0002"))), str)


def test_focus_toggles_the_milestone() -> None:
    stage = _task("M-0001", kind="milestone")
    child = _task("T-0001", parent="M-0001")
    assert selection.focus(_sel(child, stage)) == Focus("p", ("M-0001",))
    focused = _task("M-0001", kind="milestone", focus=True)
    assert selection.focus(_sel(focused)) == Unfocus("p", ("M-0001",))
    assert isinstance(selection.focus(_sel(_task("T-0002"))), str)


def test_fix_offers_the_replacements_then_the_drop() -> None:
    old = _task("T-0001", status="cancelled", replaced_by=["T-0003"])
    new = _task("T-0003")
    stuck = _task("T-0002", depends_on=["T-0001"])
    assert selection.fixes(_sel(stuck, old, new)) == [
        FixDependency("p", "T-0002", "T-0001", ("T-0003",)),
        FixDependency("p", "T-0002", "T-0001"),
    ]
    assert isinstance(selection.fixes(_sel(_task("T-0004"))), str)


def test_simple_requests() -> None:
    task = _task("T-0001")
    assert selection.note(_sel(task)) == AddNote("p", "T-0001", "")
    assert selection.priority(_sel(task), 0) == SetPriority("p", "T-0001", 0)
    assert selection.open_(_sel(task), Target.claude) == Open("p", "T-0001", Target.claude)


def test_done_on_a_task_with_open_deps_says_why() -> None:
    dep = _task("T-0001")
    mine = _task("T-0002", owner="human", depends_on=["T-0001"])
    said = selection.done(_sel(mine, dep))
    assert isinstance(said, str)
    assert said.startswith("T-0002 depends on unfinished")
