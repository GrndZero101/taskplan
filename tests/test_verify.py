"""M4: the verify gate on `tp task done`, `tp task verify`, and the verify runner itself."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from taskplan.commands.args import task_data
from taskplan.errors import ErrorCode, TpError
from taskplan.gitinfo import head_sha
from taskplan.store import Store
from taskplan.verify import (
    OUTPUT_TAIL_CHARS,
    TIMEOUT_EXIT_CODE,
    resolve_shell,
    run_verify,
    tail,
    verify_env,
)
from tests.helpers import BAD_CMD, OK_CMD, SLOW_CMD, FixedClock, Runner


def _doing(tp: Runner, verify: str | None, *extra: str) -> None:
    """Add T-0001 with `verify` and start it."""
    args = ["add", "Work", *extra]
    if verify is not None:
        args += ["--verify", verify]
    assert tp(*args).code == 0
    assert tp("start", "T-0001").code == 0


# --- done ---------------------------------------------------------------------------------------


def test_a_passing_verify_closes_the_task(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, OK_CMD)
    result = tp("--json", "--full", "done", "T-0001", "--commit", "abc1234")
    assert result.code == 0
    task = result.data
    assert task["status"] == "done"
    assert task["done_at"]
    assert task["commit"] == "abc1234"
    assert task["last_verify"]["exit_code"] == 0
    assert tp("--json", "log").data[-1]["action"] == "done"


def test_a_failing_verify_leaves_the_task_doing(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, BAD_CMD)
    result = tp("--json", "done", "T-0001")
    assert result.code == 2
    error = result.error
    assert error["code"] == "E_VERIFY_FAILED"
    assert error["details"]["exit_code"] == 3
    assert "boom" in error["details"]["output_tail"]
    shown = tp("--json", "show", "T-0001").data
    assert shown["status"] == "doing"
    assert shown["last_verify"]["exit_code"] == 3
    assert "boom" in shown["last_verify"]["output_tail"]


def test_a_failing_verify_is_readable_without_json(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, BAD_CMD)
    result = tp("done", "T-0001")
    assert result.code == 2
    assert not result.out
    assert "verify for T-0001 failed: exited 3" in result.err


def test_a_timeout_fails_the_gate(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, SLOW_CMD)
    result = tp("--json", "done", "T-0001", "--timeout", "0.5")
    assert result.code == 2
    assert result.error["details"]["timed_out"] is True
    assert result.error["details"]["exit_code"] == TIMEOUT_EXIT_CODE
    assert "timed out" in result.error["details"]["output_tail"]


def test_the_verify_runs_from_the_repo_root_with_the_task_id(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = "import os, pathlib; ok = pathlib.Path('.plan').is_dir() and os.environ['TP_TASK_ID'] == 'T-0001'; raise SystemExit(0 if ok else 1)"
    _doing(tp, check)
    deep = store_root / "src" / "pkg"
    deep.mkdir(parents=True)
    monkeypatch.chdir(deep)
    assert tp("done", "T-0001").code == 0


def test_no_verify_command_is_refused_for_a_task(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, None)
    result = tp("--json", "done", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_NO_VERIFY"


def test_a_chore_needs_no_verify_command(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, None, "--kind", "chore")
    assert tp("done", "T-0001").code == 0


def test_require_verify_false_allows_no_command(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_REQUIRE_VERIFY", "false")
    _doing(tp, None)
    assert tp("done", "T-0001").code == 0


def test_skip_verify_records_the_reason(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, BAD_CMD)
    args = ["--json", "--full", "done", "T-0001", "--skip-verify", "--reason", "needs hardware"]
    task = tp(*args).data
    assert task["status"] == "done"
    assert "verify-skipped" in task["tags"]
    assert task["notes"][-1]["text"] == "verify skipped: needs hardware"
    assert task["last_verify"] is None


def test_skip_verify_needs_a_reason(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, BAD_CMD)
    assert tp("--json", "done", "T-0001", "--skip-verify").error["code"] == "E_USAGE"


def test_skip_verify_can_be_disabled(tp: Runner, store_root: Path) -> None:
    (store_root / ".plan" / "config.toml").write_text(
        "allow_skip_verify = false\n", encoding="utf-8"
    )
    _doing(tp, BAD_CMD)
    result = tp("--json", "done", "T-0001", "--skip-verify", "--reason", "x")
    assert result.code == 1
    assert result.error["code"] == "E_SKIP_DISABLED"


def test_a_todo_task_needs_force_start(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work", "--verify", OK_CMD)
    assert tp("--json", "done", "T-0001").error["code"] == "E_TRANSITION"
    task = tp("--json", "--full", "done", "T-0001", "--force-start").data
    assert task["status"] == "done"
    assert task["started_at"]


# A verify command that passes only while M-0001 is still todo in the store, as `tp task done` found it.
MILESTONE_STILL_TODO = (
    "import json, pathlib; "
    "lines = pathlib.Path('.plan/tasks.jsonl').read_text(encoding='utf-8').splitlines(); "
    "status = {t['id']: t['status'] for t in map(json.loads, lines)}; "
    "raise SystemExit(0 if status['M-0001'] == 'todo' else 1)"
)


def test_a_milestone_closes_from_todo_without_a_start(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone", "--verify", MILESTONE_STILL_TODO)
    tp("add", "A", "--parent", "M-0001", "--kind", "chore")
    tp("start", "T-0001")
    tp("done", "T-0001")
    closed = tp("--json", "--full", "done", "M-0001").data
    assert closed["status"] == "done"
    assert closed["started_at"] is None
    actions = [event["action"] for event in tp("--json", "log", "--task", "M-0001").data]
    assert actions == ["add", "done"]


def test_a_blocked_milestone_still_cannot_close(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone", "--verify", OK_CMD)
    tp("block", "M-0001", "--reason", "waiting")
    assert tp("--json", "done", "M-0001").error["code"] == "E_TRANSITION"


def test_unfinished_dependencies_block_done(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "First")
    tp("add", "Second", "--dep", "T-0001", "--verify", OK_CMD)
    tp("start", "T-0002", "--force")
    result = tp("--json", "done", "T-0002")
    assert result.code == 1
    assert result.error["code"] == "E_DEPS_NOT_DONE"


def test_a_milestone_needs_its_children_closed(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone", "--verify", OK_CMD)
    tp("add", "A", "--parent", "M-0001", "--kind", "chore")
    tp("add", "B", "--parent", "M-0001")
    tp("start", "M-0001")
    refused = tp("--json", "done", "M-0001")
    assert refused.error["code"] == "E_CHILDREN_OPEN"
    assert refused.error["details"]["open"] == ["T-0001", "T-0002"]
    tp("start", "T-0001")
    tp("done", "T-0001")
    tp("cancel", "T-0002", "--reason", "out of scope")
    assert tp("--json", "done", "M-0001").data["status"] == "done"


def test_commit_and_commit_head_are_exclusive(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp, OK_CMD)
    assert (
        tp("--json", "done", "T-0001", "--commit", "a", "--commit-head").error["code"] == "E_USAGE"
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_commit_head_records_head(tp: Runner, store_root: Path) -> None:
    git = shutil.which("git") or "git"
    base = [git, "-C", str(store_root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*base, "init", "-q"], check=True)  # noqa: S603
    subprocess.run([*base, "commit", "-q", "--allow-empty", "-m", "init"], check=True)  # noqa: S603
    sha = head_sha(store_root)
    assert len(sha) == 40
    _doing(tp, OK_CMD)
    assert tp("--json", "done", "T-0001", "--commit-head").data["commit"] == sha


def test_head_sha_reports_a_repo_without_commits(tmp_path: Path) -> None:
    with pytest.raises(TpError, match="cannot read HEAD"):
        head_sha(tmp_path, run=_failing_git)


def _failing_git(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    del kwargs
    stderr: str = "fatal: not a git repository"
    return subprocess.CompletedProcess[str](argv, 128, stdout="", stderr=stderr)


# --- tp task verify ----------------------------------------------------------------------------------


def test_verify_records_without_changing_status(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work", "--verify", OK_CMD)
    task = tp("--json", "--full", "verify", "T-0001").data
    assert task["status"] == "todo"
    assert task["last_verify"]["exit_code"] == 0


def test_verify_failure_is_exit_2(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work", "--verify", BAD_CMD)
    assert tp("--json", "verify", "T-0001").code == 2
    assert tp("--json", "show", "T-0001").data["last_verify"]["exit_code"] == 3


def test_verify_without_a_command(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    assert tp("--json", "verify", "T-0001").error["code"] == "E_NO_VERIFY"


def test_a_missing_verify_shell_names_the_setting(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    tp("add", "Work", "--verify", OK_CMD)
    monkeypatch.setenv("TP_VERIFY_SHELL", "no-such-shell-anywhere")
    result = tp("--json", "verify", "T-0001")
    assert result.code == 1
    assert "verify_shell" in result.error["details"]["hint"]


# --- tp task verify on a closed task writes nothing --------------------------------------------------


def _plan_bytes(root: Path) -> tuple[bytes, bytes]:
    """Return the bytes of `tasks.jsonl` and `events.jsonl`."""
    plan = root / ".plan"
    return (plan / "tasks.jsonl").read_bytes(), (plan / "events.jsonl").read_bytes()


def _closed(tp: Runner, status: str, verify: str) -> None:
    """Add T-0001 with `verify` and close it as `status`, done or cancelled, without running it."""
    assert tp("add", "Work", "--verify", verify).code == 0
    if status == "done":
        args = ["done", "T-0001", "--force-start", "--skip-verify", "--reason", "closed by hand"]
    else:
        args = ["cancel", "T-0001", "--reason", "not needed"]
    assert tp(*args).code == 0


CLOSED_STATUSES = pytest.mark.parametrize("status", ["done", "cancelled"])


@CLOSED_STATUSES
def test_a_passing_verify_on_a_closed_task_writes_nothing(
    tp: Runner, store_root: Path, status: str
) -> None:
    _closed(tp, status, OK_CMD)
    before = _plan_bytes(store_root)
    result = tp("--json", "verify", "T-0001")
    assert result.code == 0
    assert _plan_bytes(store_root) == before
    data = result.data
    assert data["recorded"] is False
    assert data["status"] == status
    assert data["verify"]["exit_code"] == 0
    assert set(data["verify"]) == {"exit_code", "seconds"}


@CLOSED_STATUSES
def test_a_failing_verify_on_a_closed_task_writes_nothing(
    tp: Runner, store_root: Path, status: str
) -> None:
    _closed(tp, status, BAD_CMD)
    before = _plan_bytes(store_root)
    result = tp("--json", "verify", "T-0001")
    assert result.code == 2
    assert _plan_bytes(store_root) == before
    error = result.error
    assert error["code"] == "E_VERIFY_FAILED"
    assert error["details"]["exit_code"] == 3
    assert "boom" in error["details"]["output_tail"]
    assert error["details"]["recorded"] is False
    assert "not recorded" in error["details"]["hint"]


@pytest.mark.parametrize("verify", [OK_CMD, BAD_CMD])
def test_verify_on_a_closed_task_writes_no_local_output(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch, verify: str
) -> None:
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    _closed(tp, "done", verify)
    gitignore = store_root / ".plan" / ".gitignore"
    ignored = gitignore.read_bytes()
    before = _plan_bytes(store_root)
    assert tp("--json", "verify", "T-0001").code in {0, 2}
    assert _plan_bytes(store_root) == before
    assert not (store_root / ".plan" / ".verify" / "T-0001.txt").exists()
    assert gitignore.read_bytes() == ignored


def test_verify_on_a_closed_task_needs_no_write_access(tp: Runner, store_root: Path) -> None:
    _closed(tp, "done", OK_CMD)
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write('min_tp_version = "99.0"\n')
    result = tp("--json", "verify", "T-0001")
    assert result.code == 0
    assert result.data["recorded"] is False


def test_full_verify_on_a_closed_task_prints_the_stored_task(tp: Runner, store_root: Path) -> None:
    _closed(tp, "done", OK_CMD)
    stored = {task.id: task for task in Store.at(store_root).load_tasks()}["T-0001"]
    data = tp("--json", "--full", "verify", "T-0001").data
    assert data == task_data(stored) | {"recorded": False}
    assert data["last_verify"] is None


def test_the_human_line_says_a_closed_task_was_not_recorded(tp: Runner, store_root: Path) -> None:
    del store_root
    _closed(tp, "cancelled", OK_CMD)
    result = tp("verify", "T-0001")
    assert result.code == 0
    assert "verify passed, not recorded (cancelled)" in result.out


def test_a_failing_verify_on_a_closed_task_says_so_without_json(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    _closed(tp, "done", BAD_CMD)
    result = tp("verify", "T-0001")
    assert result.code == 2
    assert "not recorded" in result.err


@pytest.mark.parametrize("setup", [(), ("start", "T-0001"), ("block", "T-0001", "--reason", "x")])
def test_verify_on_an_open_task_records_it(
    tp: Runner, store_root: Path, setup: tuple[str, ...]
) -> None:
    tp("add", "Work", "--verify", OK_CMD)
    if setup:
        assert tp(*setup).code == 0
    tasks_before, events_before = _plan_bytes(store_root)
    data = tp("--json", "verify", "T-0001").data
    assert "recorded" not in data
    tasks_after, events_after = _plan_bytes(store_root)
    assert tasks_after != tasks_before
    new_events = events_after.removeprefix(events_before).decode("utf-8").splitlines()
    assert [json.loads(line)["action"] for line in new_events] == ["verify"]
    stored = tp("--json", "show", "T-0001").data["last_verify"]
    assert stored["exit_code"] == data["verify"]["exit_code"] == 0
    assert stored["duration_s"] == data["verify"]["seconds"]


# --- the runner ---------------------------------------------------------------------------------


def test_run_verify_keeps_only_the_output_tail(tmp_path: Path) -> None:
    command = "print('x' * 10000, end=''); print('END', end='')"
    result = run_verify(
        command,
        cwd=tmp_path,
        timeout=30,
        env=verify_env("T-0001"),
        shell=sys.executable,
        now=FixedClock(),
    )
    assert result.passed
    assert len(result.output_tail) == OUTPUT_TAIL_CHARS
    assert result.output_tail.endswith("END")


def test_run_verify_captures_stderr_too(tmp_path: Path) -> None:
    command = "import sys; sys.stderr.write('to stderr'); raise SystemExit(5)"
    result = run_verify(
        command, cwd=tmp_path, timeout=30, env=verify_env("T-0001"), shell=sys.executable
    )
    assert not result.passed
    assert result.exit_code == 5
    assert "to stderr" in result.output_tail


def test_run_verify_measures_with_the_injected_clock(tmp_path: Path) -> None:
    ticks = iter([10.0, 12.5])
    result = run_verify(
        OK_CMD,
        cwd=tmp_path,
        timeout=30,
        env=verify_env("T-0001"),
        shell=sys.executable,
        clock=ticks.__next__,
    )
    assert result.duration_s == 2.5


def test_tail_and_shell_resolution() -> None:
    assert tail("abcdef", 3) == "def"
    assert tail("ab", 3) == "ab"
    assert resolve_shell("bash", which=_found) == "/usr/bin/bash"
    with pytest.raises(TpError) as raised:
        resolve_shell("nope", which=_missing)
    assert raised.value.code is ErrorCode.E_VALIDATION


def _found(name: str) -> str:
    return f"/usr/bin/{name}"


def _missing(name: str) -> None:
    del name
