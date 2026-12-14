"""Branch, plan-commit and preflight helpers: `tp task start --branch`, `--commit-plan`, `tp store preflight`.

Each test builds a repository on `main` in `tmp_path` that tracks `.plan/`, as a project committing
its plan does. Verify and preflight commands are Python source (see `conftest.py`).
"""

import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.gitops import commit_type, fill, slug
from taskplan.models import Kind, Task
from tests.gitrepo import (
    commit_all,
    git,
    give_git_identity,
    hide_git_config,
    init_repo,
    needs_git,
    write,
)
from tests.helpers import OK_CMD, Runner

FAIL_CMD = "raise SystemExit(1)"


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config, and give `tp`'s own commits an identity."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)


@pytest.fixture
def repo(tp: Runner, tmp_path: Path) -> Path:
    """Return a repository on `main` with the store committed and task T-0001 added."""
    init_repo(tmp_path)
    assert tp("init").code == 0
    assert tp("add", "Parse the Input file!", "--verify", OK_CMD).code == 0
    commit_all(tmp_path, "chore: plan")
    return tmp_path


def _configure(root: Path, text: str) -> None:
    """Append `text` to the store's config file."""
    with (root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(text)


@needs_git
def test_start_branch_cuts_a_branch_named_from_the_task(tp: Runner, repo: Path) -> None:
    result = tp("--json", "start", "T-0001", "--branch")
    assert result.code == 0
    assert result.data["status"] == "doing"
    assert result.data["branch_created"] == "task/T-0001-parse-the-input-file"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "task/T-0001-parse-the-input-file"


@needs_git
def test_start_branch_names_the_type_from_the_kind(tp: Runner, repo: Path) -> None:
    _configure(repo, 'branch_template = "{type}/{id}-{slug}"\n')
    assert tp("add", "Crash on empty save", "--kind", "bug").code == 0
    commit_all(repo, "chore: plan")
    result = tp("--json", "start", "T-0002", "--branch")
    assert result.data["branch_created"] == "fix/T-0002-crash-on-empty-save"


@needs_git
def test_start_branch_refuses_a_dirty_tree_and_makes_nothing(tp: Runner, repo: Path) -> None:
    write(repo, "scratch.txt")
    result = tp("--json", "start", "T-0001", "--branch")
    assert result.code == 1
    assert result.error["code"] == "E_PREFLIGHT"
    assert git(repo, "branch", "--list", "task/*") == ""
    assert tp("--json", "show", "T-0001").data["status"] == "todo"


@needs_git
def test_start_branch_refuses_a_branch_that_exists(tp: Runner, repo: Path) -> None:
    git(repo, "branch", "task/T-0001-parse-the-input-file")
    result = tp("--json", "start", "T-0001", "--branch")
    assert result.error["code"] == "E_CONFLICT"
    assert "git switch" in result.error["details"]["hint"]


@needs_git
def test_commit_plan_commits_only_the_store_with_the_trailer(tp: Runner, repo: Path) -> None:
    tp("start", "T-0001", "--branch")
    write(repo, "src/x.py")
    result = tp("--json", "done", "T-0001", "--commit-plan")
    assert result.code == 0
    sha = result.data["plan_commit"]
    changed = git(repo, "show", "--name-only", "--format=", sha).splitlines()
    assert changed
    assert all(path.startswith(".plan/") for path in changed)
    message = git(repo, "log", "-1", "--format=%B", sha)
    assert message.splitlines()[0] == "chore(plan): close T-0001"
    assert message.endswith("Task: T-0001")
    assert "src/x.py" in git(repo, "status", "--porcelain", "--untracked-files=all")


@needs_git
def test_a_rejected_plan_commit_leaves_the_task_done(tp: Runner, repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "commit-msg"
    hook.write_text(
        "#!/bin/sh\necho rejected by hook >&2\nexit 1\n", encoding="utf-8", newline="\n"
    )
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001", "--commit-plan")
    assert result.code == 1
    assert result.error["code"] == "E_GIT"
    assert "rejected by hook" in result.error["details"]["git_output"]
    assert tp("--json", "show", "T-0001").data["status"] == "done"


def _warning_codes(data: dict[str, object]) -> list[str]:
    """Return the codes of the warnings a command reported, in order."""
    warnings = data.get("warnings", [])
    assert isinstance(warnings, list)
    return [warning["code"] for warning in warnings]


@needs_git
def test_done_without_commit_plan_warns_that_the_plan_is_uncommitted(
    tp: Runner, repo: Path
) -> None:
    del repo
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001")
    assert result.code == 0
    assert _warning_codes(result.data) == ["plan-uncommitted"]
    message = result.data["warnings"][0]["message"]
    assert "--fold-plan" in message
    assert "--commit-plan" in message


@needs_git
def test_done_with_commit_plan_does_not_warn(tp: Runner, repo: Path) -> None:
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001", "--commit-plan")
    assert result.code == 0
    assert "plan-uncommitted" not in _warning_codes(result.data)
    assert git(repo, "status", "--porcelain", "--", ".plan") == ""


@needs_git
def test_done_does_not_warn_when_git_ignores_the_plan(tp: Runner, tmp_path: Path) -> None:
    init_repo(tmp_path)
    write(tmp_path, ".gitignore", ".plan/\n")
    commit_all(tmp_path, "chore: ignore the plan")
    assert tp("init").code == 0
    assert tp("add", "Parse", "--verify", OK_CMD).code == 0
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001")
    assert result.code == 0
    assert "plan-uncommitted" not in _warning_codes(result.data)


def test_done_outside_git_does_not_warn(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Parse", "--verify", OK_CMD).code == 0
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001")
    assert result.code == 0
    assert "plan-uncommitted" not in _warning_codes(result.data)


@needs_git
def test_approve_without_commit_plan_warns_that_the_plan_is_uncommitted(
    tp: Runner, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    commit_all(repo, "chore: plan")
    result = tp("--json", "approve", "C-0001")
    assert result.code == 0
    assert _warning_codes(result.data) == ["plan-uncommitted"]


@needs_git
def test_preflight_on_main_with_a_failing_command_reports_two_failures(
    tp: Runner, repo: Path
) -> None:
    _configure(repo, f'preflight = ["{FAIL_CMD}"]\n')
    commit_all(repo, "chore: preflight")
    result = tp("--json", "preflight")
    assert result.code == 1
    assert result.error["code"] == "E_PREFLIGHT"
    checks = {check["name"]: check["ok"] for check in result.error["details"]["checks"]}
    assert checks == {"git-repo": True, "clean-tree": True, "not-main": False, FAIL_CMD: False}


@needs_git
def test_preflight_passes_on_a_branch(tp: Runner, repo: Path) -> None:
    _configure(repo, f'preflight = ["{OK_CMD}"]\n')
    commit_all(repo, "chore: preflight")
    git(repo, "switch", "-q", "-c", "work")
    result = tp("--json", "preflight")
    assert result.code == 0
    assert [check["ok"] for check in result.data["checks"]] == [True, True, True, True]


@needs_git
def test_preflight_on_start_refuses_on_main_and_runs_after_the_branch(
    tp: Runner, repo: Path
) -> None:
    _configure(repo, "preflight_on_start = true\n")
    commit_all(repo, "chore: preflight")
    refused = tp("--json", "start", "T-0001")
    assert refused.error["code"] == "E_PREFLIGHT"
    assert tp("--json", "show", "T-0001").data["status"] == "todo"
    started = tp("--json", "start", "T-0001", "--branch")
    assert started.code == 0
    names = [check["name"] for check in started.data["preflight"]]
    assert names == ["git-repo", "not-main"]


@needs_git
def test_preflight_output_in_local_mode_goes_to_a_file(tp: Runner, repo: Path) -> None:
    _configure(
        repo, 'verify_output = "local"\npreflight = ["print(42)"]\npreflight_allow_main = true\n'
    )
    commit_all(repo, "chore: preflight")
    check = tp("--json", "preflight").data["checks"][-1]
    assert check["output"] is None
    assert check["output_file"] == ".plan/.verify/preflight-1.txt"
    text = (repo / ".plan" / ".verify" / "preflight-1.txt").read_text(encoding="utf-8")
    assert "42" in text


def test_preflight_outside_git_fails_the_repository_check(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "preflight")
    assert result.code == 1
    assert result.error["details"]["checks"] == [
        {
            "name": "git-repo",
            "ok": False,
            "detail": result.error["details"]["checks"][0]["detail"],
            "output": None,
            "output_file": None,
        }
    ]


def test_slug_joins_lower_case_words_within_forty_characters() -> None:
    assert slug("Parse the Input file!") == "parse-the-input-file"
    assert len(slug("word " * 30)) <= 40
    assert not slug("word " * 30).endswith("-")
    assert slug("!!!") == "task"


def test_slug_cuts_a_long_title_at_a_word_boundary() -> None:
    title = "UI: dismiss/close leader screens and reposition the panel"
    assert slug(title) == "ui-dismiss-close-leader-screens-and"
    assert slug("x" * 50) == "x" * 40


STAMP = datetime(2026, 11, 26, tzinfo=UTC)


def _task(kind: Kind, meta: dict[str, object] | None = None) -> Task:
    """Return task T-0001 of `kind`, with `meta`."""
    return Task(
        id="T-0001",
        title="Fix it",
        kind=kind,
        meta=meta or {},
        created_at=STAMP,
        updated_at=STAMP,
    )


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (Kind.task, "feat"),
        (Kind.milestone, "feat"),
        (Kind.bug, "fix"),
        (Kind.chore, "chore"),
        (Kind.checkpoint, "chore"),
    ],
)
def test_commit_type_follows_the_kind(kind: Kind, expected: str) -> None:
    assert commit_type(_task(kind)) == expected


def test_commit_type_prefers_meta_type() -> None:
    assert commit_type(_task(Kind.task, {"type": "Docs"})) == "docs"
    assert commit_type(_task(Kind.bug, {"type": " "})) == "fix"


def test_fill_replaces_type() -> None:
    assert fill("{type}/{id}-{slug}", _task(Kind.bug)) == "fix/T-0001-fix-it"
