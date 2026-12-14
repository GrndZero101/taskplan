"""Path rules: protected paths refuse `tp task done`, tag rules tag a task by the files it changed.

Each git test builds a repository in `tmp_path` on `main`, initializes the store, and works on a
branch, as a project would. Verify commands are Python source (see `conftest.py`).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from taskplan.gate import DoneRequest, GatePolicy, GateTools, complete
from taskplan.pathrules import PathRule, evaluate, matches
from taskplan.store import Store
from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git, write
from tests.helpers import OK_CMD, Runner

RULES = """
[[path_rules]]
glob = "tests/golden/**"
action = "protect"

[[path_rules]]
glob = "src/app/core/**"
action = "tag"
tag = "calc"
"""
# Writes `ran.txt` in the repo root, so a test can tell whether the verify command ran.
MARK_CMD = "open('ran.txt', 'w').close()"


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config."""
    hide_git_config(monkeypatch, tmp_path)


@pytest.fixture
def branch_repo(tp: Runner, tmp_path: Path) -> Path:
    """Return a repository with the rules configured, on branch `work` off `main`."""
    init_repo(tmp_path, ignore="no-gitconfig\nran.txt\n")
    assert tp("init").code == 0
    with (tmp_path / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(RULES)
    write(tmp_path, "tests/golden/a.yaml", "expected: 1\n")
    write(tmp_path, "src/app/core/x.py", "X = 1\n")
    commit_all(tmp_path, "chore: base")
    git(tmp_path, "switch", "-q", "-c", "work")
    return tmp_path


def _start(tp: Runner, verify: str = OK_CMD) -> None:
    """Add T-0001 with `verify` and start it."""
    assert tp("add", "Step", "--verify", verify).code == 0
    assert tp("start", "T-0001").code == 0


@needs_git
def test_a_protected_change_refuses_done_before_verify_runs(tp: Runner, branch_repo: Path) -> None:
    _start(tp, MARK_CMD)
    write(branch_repo, "tests/golden/a.yaml", "expected: 2\n")
    commit_all(branch_repo, "feat: change the fixture")
    result = tp("--json", "done", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_PROTECTED_PATH"
    assert result.error["details"]["files"] == [
        {"path": "tests/golden/a.yaml", "globs": ["tests/golden/**"]}
    ]
    assert not (branch_repo / "ran.txt").exists()
    assert tp("--json", "show", "T-0001").data["status"] == "doing"


@needs_git
def test_an_allowed_path_lets_the_task_close(
    tp: Runner, branch_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start(tp)
    write(branch_repo, "tests/golden/a.yaml", "expected: 2\n")
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    edited = tp("--json", "--full", "edit", "T-0001", "--allow-path", "tests\\golden\\**")
    assert edited.data["allow_paths"] == ["tests/golden/**"]
    result = tp("--json", "done", "T-0001")
    assert result.code == 0
    assert result.data["status"] == "done"
    assert "implied_tags" not in result.data  # the ack drops an empty extra


def test_allowing_a_path_needs_a_terminal(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Step", "--verify", OK_CMD)
    result = tp("--json", "edit", "T-0001", "--allow-path", "x/**")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    added = tp("--json", "add", "Other", "--allow-path", "x/**")
    assert added.error["code"] == "E_USAGE"


def test_a_bulk_file_allowing_a_path_needs_a_terminal(tp: Runner, store_root: Path) -> None:
    plan = store_root / "plan.json"
    plan.write_text(json.dumps([{"title": "A", "allow_paths": ["x/**"]}]), encoding="utf-8")
    result = tp("--json", "add", "--from-file", str(plan))
    assert result.error["code"] == "E_USAGE"
    assert tp("--json", "list").data == []


def test_removing_an_allowed_path_needs_no_terminal(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    tp("add", "Step", "--verify", OK_CMD, "--allow-path", "x/**")
    monkeypatch.delenv("TP_APPROVE_REQUIRES_TTY")
    result = tp("--json", "edit", "T-0001", "--rm-allow-path", "x/**")
    assert result.code == 0
    assert "allow_paths" not in result.data


@needs_git
def test_a_tag_rule_tags_the_task_on_done(tp: Runner, branch_repo: Path) -> None:
    _start(tp)
    write(branch_repo, "src/app/core/x.py", "X = 2\n")
    result = tp("--json", "--full", "done", "T-0001")
    assert result.code == 0
    assert result.data["implied_tags"] == ["calc"]
    assert result.data["tags"] == ["calc"]
    done_event = tp("--json", "log", "--task", "T-0001").data[-1]
    assert done_event["after"]["tags"] == ["calc"]


@needs_git
def test_changes_lists_untracked_files_and_leaves_out_the_store(
    tp: Runner, branch_repo: Path
) -> None:
    _start(tp)
    write(branch_repo, "src/new.py")
    write(branch_repo, "tests/golden/a.yaml", "expected: 3\n")
    data = tp("--json", "changes", "T-0001").data
    paths = [item["path"] for item in data["files"]]
    assert paths == ["src/new.py", "tests/golden/a.yaml"]
    assert data["blocked"] == ["tests/golden/a.yaml"]
    assert data["note"] is None
    assert not any(path.startswith(".plan/") for path in paths)


@needs_git
def test_changes_on_main_lists_nothing_and_says_why(tp: Runner, branch_repo: Path) -> None:
    _start(tp)
    git(branch_repo, "switch", "-q", "main")
    data = tp("--json", "changes", "T-0001").data
    assert data["files"] == []
    assert data["note"] == "on main: no branch to compare"


@needs_git
def test_a_main_ref_that_does_not_resolve_refuses_done(
    tp: Runner, branch_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del branch_repo
    _start(tp)
    monkeypatch.setenv("TP_MAIN_REF", "trunk")
    result = tp("--json", "done", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_GIT"


def test_outside_a_repository_the_rules_are_skipped(tp: Runner, store_root: Path) -> None:
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(RULES)
    _start(tp)
    result = tp("--json", "done", "T-0001")
    assert result.code == 0
    assert result.data["path_rules"] == "skipped: not a git repository"


def _no_git(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
    """A git runner that fails the test if it is ever called."""
    msg = f"git was called: {args} {kwargs}"
    raise AssertionError(msg)


def _no_branch(root: Path) -> None:
    """Report no branch, without asking git."""
    del root


def test_no_rules_means_no_git_call(tp: Runner, store_root: Path) -> None:
    _start(tp)
    tools = GateTools(git=_no_git, branch=_no_branch)
    policy = GatePolicy(shell=sys.executable)
    outcome = complete(Store.at(store_root), "tester", DoneRequest("T-0001"), policy, tools)
    assert outcome.task.status == "done"
    assert outcome.extras() == {}


def test_check_reports_an_unknown_action_and_a_tag_rule_without_a_tag(
    tp: Runner, store_root: Path
) -> None:
    rules = '[[path_rules]]\nglob = "a/**"\naction = "hide"\n\n[[path_rules]]\nglob = "b/**"\naction = "tag"\n'
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(rules)
    result = tp("--json", "check")
    assert result.code == 1
    codes = [problem["code"] for problem in result.error["details"]["problems"]]
    assert codes == ["path-rule-action", "path-rule-tag"]


def test_globs_cross_directories_with_double_star() -> None:
    assert matches("tests/golden/a.yaml", "tests/golden/**")
    assert matches("tests/golden/deep/b.yaml", "tests/golden/**")
    assert not matches("tests/goldenx/a.yaml", "tests/golden/**")
    assert matches("src/app/core/x.py", "src/**/*.py")
    assert not matches("src/x.py", "tests/**")


def test_evaluate_reports_each_tag_once() -> None:
    rules = [PathRule(glob="src/**", action="tag", tag="calc")]
    report = evaluate(["src/a.py", "src/b.py"], rules, [])
    assert report.implied_tags == ["calc"]
    assert report.blocked == []
