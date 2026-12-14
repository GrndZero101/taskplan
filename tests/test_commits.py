"""Finding a task's commit after a squash merge: `tp task trailer`, `merged_in`, `tp store check --commits`.

Each git test builds a throwaway repository in `tmp_path`, with the developer's git config hidden
and the identity given on every commit, so it runs the same on any machine. `.plan/` is gitignored
in it: the store stays in the working tree while branches come and go, as it would in a project
that commits `.plan/` with each change.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from taskplan.commits import landing_map
from tests.helpers import OK_CMD, Runner

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
IDENTITY = ["-c", "user.name=Tester", "-c", "user.email=tester@example.invalid"]


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config, so no hook, signing or template reaches the test repo."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))


def git(repo: Path, *args: str) -> str:
    """Run git in `repo` and return its stripped stdout; fail the test if git fails."""
    executable = shutil.which("git")
    assert executable is not None
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [executable, *IDENTITY, "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def repo(tp: Runner, tmp_path: Path) -> Path:
    """Return a git repository on `main` with one commit and an initialized, ignored store."""
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gitignore").write_text(".plan/\nno-gitconfig\n", encoding="utf-8")
    git(tmp_path, "add", ".gitignore")
    git(tmp_path, "commit", "-q", "-m", "chore: start")
    assert tp("init").code == 0
    return tmp_path


def _squash_merge(repo: Path, branch: str, message: str) -> str:
    """Squash `branch` onto a fresh branch from main, merge it with --no-ff, return the merge."""
    git(repo, "switch", "-q", "main")
    git(repo, "switch", "-q", "-c", f"{branch}-squashed")
    git(repo, "merge", "-q", "--squash", branch)
    git(repo, "commit", "-q", "-m", message)
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", message.splitlines()[0], f"{branch}-squashed")
    git(repo, "branch", "-q", "-D", branch, f"{branch}-squashed")
    return git(repo, "rev-parse", "HEAD")


def test_trailer_prints_one_line_per_task(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "One")
    tp("add", "Two")
    result = tp("--no-json", "trailer", "T-0001", "T-0002")
    assert result.code == 0
    assert result.out == "Task: T-0001\nTask: T-0002\n"
    data = tp("--json", "trailer", "T-0001").data
    assert data == {"trailers": ["Task: T-0001"], "text": "Task: T-0001"}


def test_trailer_uses_the_configured_name(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    tp("add", "One")
    monkeypatch.setenv("TP_COMMIT_TRAILER", "Plan-Task")
    assert tp("--no-json", "trailer", "T-0001").out == "Plan-Task: T-0001\n"


def test_trailer_refuses_an_unknown_task(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "trailer", "T-0009")
    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"


@needs_git
def test_merged_in_finds_the_merge_of_a_squashed_branch(tp: Runner, repo: Path) -> None:
    tp("add", "Feature", "--verify", OK_CMD)
    git(repo, "switch", "-q", "-c", "feat/x")
    tp("start", "T-0001")
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    git(repo, "add", "x.txt")
    trailer = tp("--no-json", "trailer", "T-0001").out.strip()
    # A message of its own, or the squash recreates this very commit, SHA and all.
    git(repo, "commit", "-q", "-m", "chore(x): wip", "-m", trailer)
    done = tp("--json", "done", "T-0001", "--commit-head").data
    assert done["branch"] == "feat/x"
    branch_sha = done["commit"]
    merge = _squash_merge(repo, "feat/x", f"feat: add x\n\n{trailer}")
    shown = tp("--json", "show", "T-0001").data
    assert shown["merged_in"] == [merge]
    assert shown["commit"] == branch_sha
    assert merge[:7] in tp("export", "task", "T-0001", "--no-timestamp").out


@needs_git
def test_a_stored_commit_on_main_is_shown_as_is(tp: Runner, repo: Path) -> None:
    tp("add", "Direct", "--verify", OK_CMD)
    tp("start", "T-0001")
    head = git(repo, "rev-parse", "HEAD")
    data = tp("--json", "done", "T-0001", "--commit-head").data
    assert data["branch"] == "main"
    assert tp("--json", "show", "T-0001").data["merged_in"] == [head]


@needs_git
def test_check_commits_reports_a_done_task_until_a_trailer_lands(tp: Runner, repo: Path) -> None:
    tp("add", "Chore", "--kind", "chore")
    tp("add", "Phase", "--kind", "milestone", "--verify", OK_CMD)
    tp("start", "T-0001")
    tp("done", "T-0001")
    tp("done", "M-0001")
    assert tp("--json", "check").code == 0
    result = tp("--json", "check", "--commits")
    assert result.code == 1
    problems = result.error["details"]["problems"]
    assert [(problem["code"], problem["target"]) for problem in problems] == [
        ("no-commit", "T-0001")
    ]
    assert "Task: T-0001" in problems[0]["message"]
    git(repo, "commit", "-q", "--allow-empty", "-m", "chore: tidy", "-m", "Task: T-0001")
    assert tp("--json", "check", "--commits").code == 0


def test_check_commits_outside_git_is_a_usage_error(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Chore", "--kind", "chore")
    result = tp("--json", "check", "--commits")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_show_outside_git_has_no_merged_in(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Chore", "--kind", "chore")
    tp("start", "T-0001")
    done = tp("--json", "done", "T-0001").data
    assert "branch" not in done
    shown = tp("--json", "show", "T-0001")
    assert shown.code == 0
    assert "merged_in" not in shown.data


def testlanding_map_maps_branch_commits_to_their_merge() -> None:
    graph = [
        ("m2", ["m1", "b2"]),
        ("b2", ["b1"]),
        ("b1", ["m0"]),
        ("m1", ["m0"]),
        ("m0", []),
    ]
    assert landing_map(graph) == {"m0": "m0", "m1": "m1", "m2": "m2", "b2": "m2", "b1": "m2"}
