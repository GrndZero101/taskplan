"""Checkpoints: tasks only a person closes, with `tp task approve` at a terminal.

Under pytest stdin is never a terminal, so the terminal check refuses by default; the tests that
approve set `approve_requires_tty = false` through its variable, as the brief for the feature asks.
Git's global and system config are hidden, so the recorded `git_user` does not depend on the
machine running the tests.
"""

import dataclasses
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from taskplan.cli import app
from taskplan.gitinfo import git_user_name
from taskplan.terminal import at_terminal, stdin_is_terminal
from tests.helpers import BAD_CMD, OK_CMD, Runner

# The keys 0.1.0 wrote for every task, in order. A store using no 0.2.0 feature keeps exactly these.
V010_TASK_KEYS = [
    "id",
    "title",
    "kind",
    "status",
    "parent",
    "depends_on",
    "priority",
    "description",
    "acceptance",
    "verify",
    "docs",
    "files",
    "notes",
    "blocked_reason",
    "commit",
    "last_verify",
    "tags",
    "meta",
    "created_at",
    "updated_at",
    "started_at",
    "done_at",
]


@pytest.fixture(autouse=True)
def _no_git_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config, so `git config user.name` finds nothing."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))


@pytest.fixture
def no_tty_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the terminal check off, as a test or a guard-free project would."""
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")


def _checkpoint(tp: Runner, *args: str) -> str:
    return tp("--json", "add", "Review", "--kind", "checkpoint", *args).data["id"]


def _task(store_root: Path, task_id: str) -> dict[str, Any]:
    lines = (store_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    for line in lines:
        record = json.loads(line)
        if record["id"] == task_id:
            return record
    msg = f"{task_id} not in the store"
    raise AssertionError(msg)


def test_a_checkpoint_takes_the_checkpoint_prefix(tp: Runner, store_root: Path) -> None:
    del store_root
    assert _checkpoint(tp) == "C-0001"
    assert tp("--json", "add", "Work").data["id"] == "T-0001"
    assert _checkpoint(tp) == "C-0002"


def test_next_never_returns_a_checkpoint_and_names_it_in_details(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    _checkpoint(tp, "--priority", "0")
    result = tp("--json", "next")
    assert result.code == 3
    assert result.error["code"] == "E_EMPTY"
    assert result.error["details"]["awaiting_approval"] == ["C-0001"]
    assert "tp task approve" in result.error["details"]["hint"]


def test_start_and_done_refuse_a_checkpoint(tp: Runner, store_root: Path) -> None:
    del store_root
    _checkpoint(tp)
    for command in (["start", "C-0001"], ["done", "C-0001"], ["done", "C-0001", "--force-start"]):
        result = tp("--json", *command)
        assert result.code == 1, command
        assert result.error["code"] == "E_TRANSITION"
        assert "tp task approve" in result.error["details"]["hint"]


def test_approve_refuses_without_a_terminal(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp)
    result = tp("--json", "approve", "C-0001")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert result.error["details"]["hint"].startswith("run it yourself in a terminal")
    assert _task(store_root, "C-0001")["status"] == "todo"


@pytest.mark.usefixtures("no_tty_check")
def test_approve_closes_a_checkpoint_and_records_the_approval(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp)
    result = tp("--json", "--full", "approve", "C-0001", "--note", "read the review page")
    assert result.code == 0
    data = result.data
    assert data["status"] == "done"
    assert data["done_at"] is not None
    assert data["approval"]["actor"] == "agent"
    assert data["approval"]["note"] == "read the review page"
    assert data["approval"]["git_user"] is None
    assert set(data["approval"]) == {"ts", "actor", "git_user", "note"}
    assert _task(store_root, "C-0001")["approval"]["note"] == "read the review page"


@pytest.mark.usefixtures("no_tty_check")
def test_a_failing_verify_refuses_the_approval(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp, "--verify", BAD_CMD)
    result = tp("--json", "approve", "C-0001")
    assert result.code == 2
    assert result.error["code"] == "E_VERIFY_FAILED"
    record = _task(store_root, "C-0001")
    assert record["status"] == "todo"
    assert "approval" not in record
    tp("edit", "C-0001", "--verify", OK_CMD)
    assert tp("approve", "C-0001").code == 0


@pytest.mark.usefixtures("no_tty_check")
def test_approve_refuses_an_ordinary_task_and_open_dependencies(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Work", "--verify", OK_CMD)
    result = tp("--json", "approve", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_TRANSITION"
    assert "only checkpoints" in result.error["details"]["hint"]
    _checkpoint(tp, "--dep", "T-0001")
    assert tp("--json", "approve", "C-0001").error["code"] == "E_DEPS_NOT_DONE"


@pytest.mark.usefixtures("no_tty_check")
def test_a_task_waits_for_the_checkpoint_it_depends_on(tp: Runner, store_root: Path) -> None:
    del store_root
    _checkpoint(tp)
    tp("add", "After review", "--dep", "C-0001")
    assert tp("--json", "next").code == 3
    assert tp("--json", "show", "T-0001").data["ready"] is False
    tp("approve", "C-0001")
    assert tp("--json", "next").data["id"] == "T-0001"


@pytest.mark.usefixtures("no_tty_check")
def test_a_milestone_waits_for_a_checkpoint_child(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Phase", "--kind", "milestone", "--verify", OK_CMD)
    _checkpoint(tp, "--parent", "M-0001")
    assert tp("--json", "next").code == 3
    tp("approve", "C-0001")
    assert tp("--json", "next").data["id"] == "M-0001"


def test_status_lists_checkpoints_awaiting_approval(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    _checkpoint(tp)
    _checkpoint(tp, "--dep", "T-0001")
    status = tp("--json", "status").data
    assert status["awaiting_approval"] == ["C-0001"]
    assert status["ready"] == 1
    assert "awaiting approval: C-0001" in tp("status").out


@pytest.mark.usefixtures("no_tty_check")
def test_reopen_of_an_approved_checkpoint_clears_the_approval(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp)
    tp("approve", "C-0001")
    result = tp("--json", "reopen", "C-0001", "--reason", "found a problem")
    assert result.code == 0
    assert result.data["status"] == "todo"
    assert "approval" not in _task(store_root, "C-0001")


def test_reopen_cancel_and_rm_dep_of_a_checkpoint_need_a_terminal(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    _checkpoint(tp)
    tp("add", "After", "--dep", "C-0001")
    attempts = (
        ["cancel", "C-0001", "--reason", "skip it"],
        ["edit", "T-0001", "--rm-dep", "C-0001"],
    )
    for command in attempts:
        result = tp("--json", *command)
        assert result.code == 1, command
        assert result.error["code"] == "E_USAGE"
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    tp("approve", "C-0001")
    monkeypatch.delenv("TP_APPROVE_REQUIRES_TTY")
    result = tp("--json", "reopen", "C-0001", "--reason", "again")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_an_ordinary_task_needs_no_terminal(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work", "--kind", "chore")
    tp("add", "Other", "--dep", "T-0001")
    assert tp("edit", "T-0002", "--rm-dep", "T-0001").code == 0
    tp("start", "T-0001")
    tp("done", "T-0001")
    assert tp("reopen", "T-0001", "--reason", "again").code == 0
    assert tp("cancel", "T-0001", "--reason", "drop").code == 0


def _stop(root: Path) -> tuple[int, str, str]:
    result = CliRunner().invoke(app, ["--root", str(root), "hook", "stop"], input="{}")
    return result.exit_code, result.stdout, result.stderr


def test_stop_hook_allows_a_stop_when_only_checkpoints_await(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp)
    code, stdout, _ = _stop(store_root)
    assert code == 0
    assert "awaiting approval: C-0001" in json.loads(stdout)["systemMessage"]
    tp("add", "Ready")
    assert _stop(store_root)[0] == 2


def test_session_brief_lists_awaiting_checkpoints(tp: Runner, store_root: Path) -> None:
    del store_root
    _checkpoint(tp)
    brief = tp("hook", "session-start").out
    assert "### Awaiting approval\n- C-0001 Review" in brief


@pytest.mark.usefixtures("no_tty_check")
def test_board_marks_awaiting_and_approved_checkpoints(tp: Runner, store_root: Path) -> None:
    del store_root
    _checkpoint(tp)
    _checkpoint(tp)
    tp("approve", "C-0002")
    board = tp("export", "board", "--no-timestamp").out
    assert "- [ ] C-0001 Review — awaiting approval" in board
    assert "- [x] C-0002 Review — approved by agent " in board
    task = tp("export", "task", "C-0002", "--no-timestamp").out
    assert "| Approved | by agent, " in task


def test_check_reports_a_checkpoint_closed_without_approval(tp: Runner, store_root: Path) -> None:
    _checkpoint(tp)
    tasks_file = store_root / ".plan" / "tasks.jsonl"
    record = json.loads(tasks_file.read_text(encoding="utf-8"))
    record["status"] = "done"
    tasks_file.write_text(json.dumps(record) + "\n", encoding="utf-8")
    result = tp("--json", "check")
    assert result.code == 1
    codes = [problem["code"] for problem in result.error["details"]["problems"]]
    assert codes == ["unapproved-checkpoint"]


def test_init_claude_denies_approve_and_reopen(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["permissions"]["deny"][:2] == ["Bash(tp approve *)", "Bash(tp reopen *)"]
    tp("init", "--claude")
    again = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert again["permissions"]["deny"] == settings["permissions"]["deny"]


def test_a_store_without_checkpoints_keeps_the_010_shape(tp: Runner, store_root: Path) -> None:
    tp("add", "Work", "--verify", OK_CMD)
    tp("start", "T-0001")
    tp("done", "T-0001")
    # Every task written since 0.11.0 records when it entered its status; nothing else is new.
    assert list(_task(store_root, "T-0001")) == [*V010_TASK_KEYS, "status_since"]
    config = (store_root / ".plan" / "config.toml").read_text(encoding="utf-8")
    assert "checkpoint" not in config
    assert "approve" not in config


@dataclasses.dataclass
class FakeGit:
    """Stands in for `subprocess.run`, answering every call with `stdout` and recording it."""

    stdout: str
    calls: list[list[str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        """Record `argv` and answer with exit 0 and `stdout`."""
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=self.stdout, stderr="")


def test_git_user_name_reads_git_config(tmp_path: Path) -> None:
    fake = FakeGit(stdout="Ada Lovelace\n")
    assert git_user_name(tmp_path, run=fake) == "Ada Lovelace"
    assert fake.calls[0][1:] == ["config", "user.name"]


def test_git_user_name_is_none_when_unset(tmp_path: Path) -> None:
    assert git_user_name(tmp_path) is None


def test_the_null_device_is_not_a_terminal() -> None:
    # Windows reports NUL as a tty (a character device); an agent's tool shell often has it.
    with Path(os.devnull).open(encoding="utf-8") as null:
        assert stdin_is_terminal(null) is False
        assert at_terminal(required=True, stdin=null) is False
        assert at_terminal(required=False, stdin=null) is True
