"""The action layer: one typed request per human action, its CLI argv, and its function."""

import json
from pathlib import Path
from typing import Any

import pytest

from taskplan import actions
from taskplan.actions import (
    AddNote,
    Answer,
    Approve,
    Done,
    FixDependency,
    Focus,
    SetPriority,
    Unblock,
    Unfocus,
)
from taskplan.config import GlobalOptions
from taskplan.errors import TpError
from taskplan.models import Task
from taskplan.options import Runtime, runtime_from_options
from tests.helpers import OK_CMD, Runner


def _no_terminal(*, required: bool) -> bool:
    """Report no terminal, whatever is required."""
    del required
    return False


def _yes_terminal(*, required: bool) -> bool:
    """Report a terminal, whatever is required."""
    del required
    return True


def _rt() -> Runtime:
    """Return a runtime aimed at the store in the working directory."""
    return runtime_from_options(GlobalOptions(), Path.cwd())


def _stored(store_root: Path, task_id: str) -> dict[str, Any]:
    """Return the stored record of `task_id`."""
    lines = (store_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    found = [record for record in records if record["id"] == task_id]
    assert found, task_id
    return found[0]


def _add(tp: Runner, *args: str) -> str:
    """Add a task and return its id."""
    return tp("--json", "add", *args).data["id"]


def test_argv_qualifies_subject_only() -> None:
    fix = FixDependency("fortress", "T-0002", "T-0001", ("T-0009",))
    assert fix.argv() == [
        "task",
        "edit",
        "fortress:T-0002",
        "--rm-dep",
        "T-0001",
        "--add-dep",
        "T-0009",
    ]
    assert Approve(None, "C-0001").argv() == ["task", "approve", "C-0001"]
    assert Approve("p", "C-0001", note="ok").argv() == [
        "task",
        "approve",
        "p:C-0001",
        "--note",
        "ok",
    ]


def test_argv_of_every_other_request() -> None:
    assert Done("p", "T-0001").argv() == ["task", "done", "p:T-0001"]
    assert Done("p", "T-0001", force_start=True).argv() == [
        "task",
        "done",
        "p:T-0001",
        "--force-start",
    ]
    assert Answer("p", "T-0001", 2, "yes").argv() == ["question", "answer", "p:T-0001", "2", "yes"]
    assert Focus("p", ("M-0001", "M-0002")).argv() == ["plan", "focus", "p:M-0001", "p:M-0002"]
    assert Unfocus(None, ("M-0001",)).argv() == ["plan", "unfocus", "M-0001"]
    assert SetPriority("p", "T-0001", 0).argv() == ["task", "edit", "p:T-0001", "--priority", "0"]
    assert Unblock("p", "T-0001").argv() == ["task", "unblock", "p:T-0001"]
    assert AddNote("p", "T-0001", "hi").argv() == ["task", "note", "p:T-0001", "hi"]


def test_approve_closes_checkpoint(tp: Runner, store_root: Path) -> None:
    cid = _add(tp, "Review", "--kind", "checkpoint")
    task = actions.approve(_rt(), Approve(None, cid, note="read"), terminal=_yes_terminal)
    assert task.status == "done"
    assert _stored(store_root, cid)["approval"]["note"] == "read"


def test_approve_refuses_without_terminal(tp: Runner, store_root: Path) -> None:
    cid = _add(tp, "Review", "--kind", "checkpoint")
    with pytest.raises(TpError) as raised:
        actions.approve(_rt(), Approve(None, cid), terminal=_no_terminal)
    assert raised.value.code == "E_USAGE"
    assert _stored(store_root, cid)["status"] == "todo"


def test_done_closes_human_task(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Rotate", "--owner", "human", "--verify", OK_CMD)
    task = actions.done(_rt(), Done(None, tid, force_start=True))
    assert task.status == "done"
    assert _stored(store_root, tid)["status"] == "done"


def test_answer_records(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Decide")
    tp("ask", tid, "Docker inside?")
    actions.answer(_rt(), Answer(None, tid, 1, "no"))
    assert _stored(store_root, tid)["questions"][0]["answer"] == "no"


def test_focus_and_unfocus(tp: Runner, store_root: Path) -> None:
    mid = _add(tp, "Stage", "--kind", "milestone")
    assert actions.focus(_rt(), Focus(None, (mid,))) == [mid]
    assert _stored(store_root, mid)["focus"] is True
    assert actions.unfocus(_rt(), Unfocus(None, (mid,))) == [mid]
    assert not _stored(store_root, mid).get("focus")


def test_set_priority(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Work")
    assert actions.set_priority(_rt(), SetPriority(None, tid, 0)).priority == 0
    assert _stored(store_root, tid)["priority"] == 0


def test_unblock(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Work")
    tp("block", tid, "--reason", "waiting")
    assert actions.unblock(_rt(), Unblock(None, tid)).status == "todo"
    assert _stored(store_root, tid)["status"] == "todo"


def test_add_note(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Work")
    actions.add_note(_rt(), AddNote(None, tid, "looked at it"))
    assert _stored(store_root, tid)["notes"][-1]["text"] == "looked at it"


def test_fix_dependency_swaps_to_replacement(tp: Runner, store_root: Path) -> None:
    old = _add(tp, "Old")
    new = _add(tp, "New")
    dependent = _add(tp, "Later", "--dep", old)
    tp("cancel", old, "--reason", "moved", "--replaced-by", new)
    task = actions.fix_dependency(_rt(), FixDependency(None, dependent, old, (new,)))
    assert task.depends_on == [new]
    assert _stored(store_root, dependent)["depends_on"] == [new]


def test_run_dispatches_each_type(tp: Runner, store_root: Path) -> None:
    tid = _add(tp, "Work")
    changed = actions.run(_rt(), SetPriority(None, tid, 1))
    assert isinstance(changed, Task)
    assert changed.priority == 1
    noted = actions.run(_rt(), AddNote(None, tid, "n"))
    assert isinstance(noted, Task)
    assert noted.notes[-1].text == "n"
    assert _stored(store_root, tid)["priority"] == 1
