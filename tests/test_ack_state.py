"""The status commands acknowledge a change instead of echoing the task; `--full` echoes it.

An acknowledgement is the task's `id`, `status` and `title`, plus only what the command itself
produced, under the names 0.9.0 used: `warnings`, `plan_commit`, `branch_created`, `implied_tags`,
`added_checkpoint`, `moved_dependents`, `dependents`, and `verify` for `tp task verify`; `tp task done` and
`tp task approve` add `next`, and `waiting` when it is null (`tests/test_one_call.py`). With `--full`
each command prints the whole task, as 0.9.0 did. Human and `--quiet` output do not change.
"""

from pathlib import Path
from typing import Any

import pytest

from taskplan.commands.args import task_data
from taskplan.models import Task
from taskplan.store import Store
from tests.gitrepo import commit_all, give_git_identity, hide_git_config, init_repo, needs_git
from tests.helpers import BAD_CMD, OK_CMD, Runner

ACK_KEYS = {"id", "status", "title"}
NEVER_IN_ACK = ("description", "acceptance", "notes", "last_verify", "created_at", "tags")


@pytest.fixture(autouse=True)
def _no_tty_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the terminal check off, so `approve` runs and `cancel`/`reopen` act as a person."""
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")


def _stored(root: Path, task_id: str) -> Task:
    """Return the task `task_id` as the store holds it."""
    tasks = {task.id: task for task in Store.at(root).load_tasks()}
    return tasks[task_id]


def _add_rich(tp: Runner, *extra: str) -> None:
    """Add T-0001 with a description, two criteria and a passing verify command."""
    args = ["add", "Write the parser", "--desc", "A long description.", "--verify", OK_CMD]
    args += ["--accept", "it parses", "--accept", "it reports errors", *extra]
    assert tp(*args).code == 0


def _assert_ack(data: dict[str, Any], status: str, *produced: str) -> None:
    """Fail unless `data` is T-0001's acknowledgement at `status`, holding `produced` and no more."""
    assert set(data) == ACK_KEYS | set(produced), data
    assert data["id"] == "T-0001"
    assert data["status"] == status
    assert data["title"] == "Write the parser"
    for name in NEVER_IN_ACK:
        assert name not in data


# --- the acknowledgements ----------------------------------------------------------------------


def test_start_acknowledges(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    _assert_ack(tp("--json", "start", "T-0001").data, "doing")


def test_done_acknowledges(tp: Runner, store_root: Path) -> None:
    _add_rich(tp)
    assert tp("start", "T-0001").code == 0
    data = tp("--json", "done", "T-0001", "--commit", "abc1234").data
    _assert_ack(data, "done", "next", "waiting")
    assert data["next"] is None
    assert data["waiting"] == {}
    assert _stored(store_root, "T-0001").commit == "abc1234"


def test_verify_acknowledges_with_its_exit_code_and_seconds(tp: Runner, store_root: Path) -> None:
    _add_rich(tp)
    assert tp("start", "T-0001").code == 0
    data = tp("--json", "verify", "T-0001").data
    _assert_ack(data, "doing", "verify")
    assert set(data["verify"]) == {"exit_code", "seconds"}
    assert data["verify"]["exit_code"] == 0
    recorded = _stored(store_root, "T-0001").last_verify
    assert recorded is not None
    assert data["verify"]["seconds"] == recorded.duration_s
    assert "output_tail" not in str(data)


def test_block_and_unblock_acknowledge(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    assert tp("start", "T-0001").code == 0
    _assert_ack(
        tp("--json", "block", "T-0001", "--reason", "waiting on the vendor").data, "blocked"
    )
    _assert_ack(tp("--json", "unblock", "T-0001").data, "todo")


def test_unblock_reset_rounds_acknowledges(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    assert tp("block", "T-0001", "--reason", "stuck").code == 0
    _assert_ack(tp("--json", "unblock", "T-0001", "--reset-rounds").data, "todo")


def test_cancel_acknowledges(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    _assert_ack(tp("--json", "cancel", "T-0001", "--reason", "not needed").data, "cancelled")


def test_reopen_of_a_done_task_acknowledges(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    assert tp("done", "T-0001", "--force-start").code == 0
    _assert_ack(tp("--json", "reopen", "T-0001", "--reason", "a regression").data, "todo")


def test_note_acknowledges_without_the_notes(tp: Runner, store_root: Path) -> None:
    _add_rich(tp)
    _assert_ack(tp("--json", "note", "T-0001", "tried the fast path").data, "todo")
    notes = _stored(store_root, "T-0001").notes
    assert [note.text for note in notes] == ["tried the fast path"]


def test_approve_acknowledges(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Review the parser", "--kind", "checkpoint", "--desc", "Read it.").code == 0
    data = tp("--json", "approve", "C-0001", "--note", "read the review page").data
    assert data == {
        "id": "C-0001",
        "status": "done",
        "title": "Review the parser",
        "next": None,
        "waiting": {},
    }
    approval = _stored(store_root, "C-0001").approval
    assert approval is not None
    assert approval.note == "read the review page"


def test_cancel_acknowledges_what_it_moved_and_left(tp: Runner, store_root: Path) -> None:
    _add_rich(tp)
    assert tp("add", "Use the parser", "--dep", "T-0001").code == 0
    assert tp("add", "A better parser").code == 0
    args = ["--json", "cancel", "T-0001", "--reason", "replaced", "--replaced-by", "T-0003"]
    data = tp(*args).data
    _assert_ack(data, "cancelled", "moved_dependents")
    assert data["moved_dependents"] == ["T-0002"]
    assert _stored(store_root, "T-0002").depends_on == ["T-0003"]


def test_cancel_acknowledges_open_dependents_and_warnings(tp: Runner, store_root: Path) -> None:
    del store_root
    _add_rich(tp)
    assert tp("add", "Use the parser", "--dep", "T-0001").code == 0
    data = tp("--json", "cancel", "T-0001", "--reason", "not needed").data
    _assert_ack(data, "cancelled", "dependents", "warnings")
    assert data["dependents"] == ["T-0002"]
    assert data["warnings"]


# --- what fails still carries its output -------------------------------------------------------


@pytest.mark.parametrize("command", ["verify", "done"])
def test_a_failing_run_carries_the_output_tail(tp: Runner, store_root: Path, command: str) -> None:
    del store_root
    _add_rich(tp)
    assert tp("edit", "T-0001", "--verify", BAD_CMD).code == 0
    assert tp("start", "T-0001").code == 0
    result = tp("--json", command, "T-0001")
    assert result.code == 2
    error = result.error
    assert error["code"] == "E_VERIFY_FAILED"
    assert "boom" in error["details"]["output_tail"]
    assert error["details"]["exit_code"] == 3


# --- --full prints what 0.9.0 printed ----------------------------------------------------------


START = ("start", "T-0001")
BLOCK = ("block", "T-0001", "--reason", "stuck")
CANCEL = ("cancel", "T-0001", "--reason", "not needed")
CLOSE = ("done", "T-0001", "--force-start")


@pytest.mark.parametrize(
    ("setup", "args"),
    [
        ((), START),
        (START, ("done", "T-0001", "--commit", "abc1234")),
        (START, ("verify", "T-0001")),
        (START, BLOCK),
        (BLOCK, ("unblock", "T-0001")),
        (BLOCK, ("unblock", "T-0001", "--reset-rounds")),
        ((), CANCEL),
        (CLOSE, ("reopen", "T-0001", "--reason", "a regression")),
        ((), ("note", "T-0001", "tried the fast path")),
    ],
)
def test_full_prints_the_whole_task(
    tp: Runner, store_root: Path, setup: tuple[str, ...], args: tuple[str, ...]
) -> None:
    _add_rich(tp)
    if setup:
        assert tp(*setup).code == 0
    data = tp("--json", "--full", *args).data
    assert data == task_data(_stored(store_root, "T-0001"))


def test_full_approve_prints_the_whole_checkpoint(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Review the parser", "--kind", "checkpoint").code == 0
    data = tp("--json", "approve", "C-0001", "--full").data
    assert data == task_data(_stored(store_root, "C-0001"))
    assert data["approval"]["actor"] == "agent"


def test_full_cancel_keeps_what_it_produced(tp: Runner, store_root: Path) -> None:
    _add_rich(tp)
    assert tp("add", "Use the parser", "--dep", "T-0001").code == 0
    data = tp("--json", "--full", "cancel", "T-0001", "--reason", "not needed").data
    expected = task_data(_stored(store_root, "T-0001"))
    assert {name: data[name] for name in expected} == expected
    assert set(data) - set(expected) == {"dependents", "warnings"}
    assert data["dependents"] == ["T-0002"]


def test_tp_full_variable_prints_the_whole_task(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_rich(tp)
    monkeypatch.setenv("TP_FULL", "1")
    data = tp("--json", "note", "T-0001", "tried the fast path").data
    assert data == task_data(_stored(store_root, "T-0001"))


# --- human and --quiet output do not change ----------------------------------------------------


@pytest.mark.parametrize("mode", ["--no-json", "--quiet"])
def test_human_and_quiet_output_are_the_same_either_way(
    tp: Runner, store_root: Path, mode: str
) -> None:
    del store_root
    _add_rich(tp)
    lean = tp(mode, "note", "T-0001", "first")
    full = tp(mode, "--full", "note", "T-0001", "first")
    assert lean.code == full.code == 0
    assert lean.out == full.out
    assert lean.out.strip()


# --- what needs git: a branch, a plan commit, the recorded commit ------------------------------


@pytest.fixture
def repo(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a repository on `main` with the store committed and T-0001 added."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    init_repo(tmp_path)
    assert tp("init").code == 0
    _add_rich(tp)
    commit_all(tmp_path, "chore: plan")
    return tmp_path


@needs_git
def test_start_branch_acknowledges_the_branch_it_cut(tp: Runner, repo: Path) -> None:
    del repo
    data = tp("--json", "start", "T-0001", "--branch").data
    _assert_ack(data, "doing", "branch_created")
    assert data["branch_created"] == "task/T-0001-write-the-parser"


@needs_git
def test_done_acknowledges_the_commit_branch_and_plan_commit(tp: Runner, repo: Path) -> None:
    assert tp("start", "T-0001", "--branch").code == 0
    data = tp("--json", "done", "T-0001", "--commit-head", "--commit-plan").data
    _assert_ack(data, "done", "commit", "branch", "plan_commit", "next", "waiting")
    stored = _stored(repo, "T-0001")
    assert data["commit"] == stored.commit
    assert data["branch"] == stored.branch == "task/T-0001-write-the-parser"
    assert data["plan_commit"]


@needs_git
def test_done_does_not_echo_a_commit_it_was_given(tp: Runner, repo: Path) -> None:
    del repo
    assert tp("start", "T-0001", "--branch").code == 0
    data = tp("--json", "done", "T-0001", "--commit", "abc1234").data
    _assert_ack(data, "done", "branch", "warnings", "next", "waiting")
    assert [item["code"] for item in data["warnings"]] == ["plan-uncommitted"]


@needs_git
def test_full_done_prints_the_task_and_the_plan_commit(tp: Runner, repo: Path) -> None:
    assert tp("start", "T-0001", "--branch").code == 0
    data = tp("--json", "--full", "done", "T-0001", "--commit-head", "--commit-plan").data
    expected = task_data(_stored(repo, "T-0001"))
    assert {name: data[name] for name in expected} == expected
    assert set(data) - set(expected) == {"plan_commit"}


@needs_git
def test_full_start_branch_prints_the_task_and_the_branch(tp: Runner, repo: Path) -> None:
    data = tp("--json", "--full", "start", "T-0001", "--branch").data
    expected = task_data(_stored(repo, "T-0001"))
    assert data == expected | {"branch_created": "task/T-0001-write-the-parser"}
