"""`tp task done ID --fold-plan`: the task closes and HEAD, its work commit, is amended to carry `.plan/`.

Each test builds a repository on `main` in `tmp_path` that tracks `.plan/`, cuts a branch, and
commits the work with the task's trailer. The verify command leaves a marker file, gitignored, so
a refusal can be shown to come before verify runs. Verify commands are Python source (see
`conftest.py`).
"""

import stat
from pathlib import Path

import pytest

from taskplan.store import Store
from tests.gitrepo import (
    commit_all,
    git,
    give_git_identity,
    hide_git_config,
    init_repo,
    needs_git,
    write,
)
from tests.helpers import Runner

MARKER = "verified.txt"
MARK_CMD = f"from pathlib import Path; Path({MARKER!r}).write_text('ran', encoding='utf-8')"
WORK_MESSAGE = "feat(x): add x\n\nTask: T-0001"


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config, and give `tp`'s own commits an identity."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)


@pytest.fixture
def repo(tp: Runner, tmp_path: Path) -> Path:
    """Return a repository with T-0001 started on `feat/x`; the store is committed on `main`."""
    init_repo(tmp_path, ignore=f"no-gitconfig\n{MARKER}\n")
    assert tp("init").code == 0
    assert tp("add", "Add x", "--verify", MARK_CMD).code == 0
    commit_all(tmp_path, "chore: plan")
    git(tmp_path, "switch", "-q", "-c", "feat/x")
    assert tp("start", "T-0001").code == 0
    return tmp_path


def _work(repo: Path, message: str = WORK_MESSAGE) -> str:
    """Commit a change to `src/x.py`, with the store's changes so far, as `message`; return HEAD."""
    write(repo, "src/x.py", "x = 1\n")
    return commit_all(repo, message)


def _branch_commits(repo: Path) -> list[str]:
    """Return the commits on the branch checked out that `main` does not hold, newest first."""
    return git(repo, "rev-list", "main..HEAD").splitlines()


def _staged(repo: Path) -> list[str]:
    """Return the paths staged in the index."""
    return git(repo, "diff", "--cached", "--name-only").splitlines()


def _stored_commit(repo: Path) -> str | None:
    """Return the commit T-0001 records in the store."""
    tasks = {task.id: task for task in Store.at(repo).load_tasks()}
    return tasks["T-0001"].commit


def _warning_codes(data: dict[str, object]) -> list[str]:
    """Return the codes of the warnings a command reported, in order."""
    warnings = data.get("warnings", [])
    assert isinstance(warnings, list)
    return [warning["code"] for warning in warnings]


def _assert_untouched(tp: Runner, repo: Path, head: str, staged: list[str]) -> None:
    """Fail unless verify never ran, T-0001 is still doing, and HEAD and the index are as given."""
    assert not (repo / MARKER).exists()
    assert tp("--json", "show", "T-0001").data["status"] == "doing"
    assert git(repo, "rev-parse", "HEAD") == head
    assert _staged(repo) == staged


# --- folding -----------------------------------------------------------------------------------


@needs_git
def test_fold_plan_amends_the_work_commit_to_carry_the_plan(tp: Runner, repo: Path) -> None:
    before = _work(repo)

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 0, result.err
    assert (repo / MARKER).exists()
    head = git(repo, "rev-parse", "HEAD")
    assert result.data["folded_into"] == head
    assert head != before
    assert _branch_commits(repo) == [head]
    assert git(repo, "log", "-1", "--format=%B", "HEAD") == WORK_MESSAGE
    changed = git(repo, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert "src/x.py" in changed
    assert ".plan/tasks.jsonl" in changed
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert tp("--json", "show", "T-0001").data["status"] == "done"
    assert "plan-uncommitted" not in _warning_codes(result.data)


@needs_git
def test_the_ack_names_the_amended_commit_before_next(tp: Runner, repo: Path) -> None:
    _work(repo)

    data = tp("--json", "done", "T-0001", "--fold-plan").data

    assert list(data) == ["id", "status", "title", "branch", "folded_into", "next", "waiting"]
    assert data["status"] == "done"
    assert data["branch"] == "feat/x"


@needs_git
def test_the_commit_stays_empty_and_merged_in_finds_the_trailer(tp: Runner, repo: Path) -> None:
    _work(repo)
    assert tp("--json", "done", "T-0001", "--fold-plan").code == 0
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "feat(x): add x", "feat/x")
    merge = git(repo, "rev-parse", "HEAD")

    shown = tp("--json", "show", "T-0001").data

    assert _stored_commit(repo) is None
    assert shown.get("commit") is None
    assert shown["merged_in"] == [merge]


# --- refusals before verify --------------------------------------------------------------------


@needs_git
def test_refuses_when_head_lacks_the_trailer(tp: Runner, repo: Path) -> None:
    head = _work(repo, "feat(x): add x")

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "Task: T-0001" in result.error["message"]
    _assert_untouched(tp, repo, head, [])


@needs_git
def test_refuses_when_head_carries_another_tasks_trailer(tp: Runner, repo: Path) -> None:
    head = _work(repo, "feat(x): add x\n\nTask: T-0002")

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.error["code"] == "E_USAGE"
    _assert_untouched(tp, repo, head, [])


@needs_git
def test_refuses_when_head_is_on_a_remote_tracking_ref(
    tp: Runner, repo: Path, tmp_path: Path
) -> None:
    head = _work(repo)
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "feat/x")

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "origin/feat/x" in result.error["message"]
    _assert_untouched(tp, repo, head, [])


@needs_git
def test_refuses_when_head_is_on_main(tp: Runner, repo: Path) -> None:
    git(repo, "switch", "-q", "main")
    head = _work(repo)

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "main" in result.error["message"]
    _assert_untouched(tp, repo, head, [])


@needs_git
def test_refuses_when_head_is_reachable_from_main(tp: Runner, repo: Path) -> None:
    head = _work(repo)
    git(repo, "branch", "-q", "-f", "main", "HEAD")

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.error["code"] == "E_USAGE"
    _assert_untouched(tp, repo, head, [])


@needs_git
def test_refuses_when_something_is_staged(tp: Runner, repo: Path) -> None:
    head = _work(repo)
    write(repo, "src/y.py", "y = 1\n")
    git(repo, "add", "src/y.py")

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "src/y.py" in result.error["message"]
    _assert_untouched(tp, repo, head, ["src/y.py"])


@needs_git
def test_refuses_when_git_ignores_the_plan(tp: Runner, repo: Path) -> None:
    write(repo, ".gitignore", f"no-gitconfig\n{MARKER}\n.plan/\n")
    git(repo, "rm", "-q", "-r", "--cached", ".plan")
    head = _work(repo)

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.error["code"] == "E_USAGE"
    assert "ignores" in result.error["message"]
    _assert_untouched(tp, repo, head, [])


def test_refuses_outside_git(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Add x", "--verify", MARK_CMD).code == 0
    assert tp("start", "T-0001").code == 0

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "git repository" in result.error["message"]
    assert not (store_root / MARKER).exists()
    assert tp("--json", "show", "T-0001").data["status"] == "doing"


@needs_git
@pytest.mark.parametrize(
    "flags", [["--commit", "abc1234"], ["--commit-head"], ["--commit-plan"]], ids=str
)
def test_refuses_another_commit_flag(tp: Runner, repo: Path, flags: list[str]) -> None:
    head = _work(repo)

    result = tp("--json", "done", "T-0001", "--fold-plan", *flags)

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert flags[0] in result.error["message"]
    _assert_untouched(tp, repo, head, [])


@needs_git
@pytest.mark.parametrize(
    ("kind", "task_id"), [("milestone", "M-0001"), ("checkpoint", "C-0001")], ids=str
)
def test_refuses_a_milestone_or_a_checkpoint(
    tp: Runner, repo: Path, kind: str, task_id: str
) -> None:
    assert tp("add", "Phase", "--kind", kind, "--verify", MARK_CMD).code == 0
    _work(repo, f"chore: plan\n\nTask: {task_id}")

    result = tp("--json", "done", task_id, "--fold-plan")

    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "--commit-plan" in result.error["details"]["hint"]
    assert not (repo / MARKER).exists()


@needs_git
def test_an_unknown_task_is_not_found(tp: Runner, repo: Path) -> None:
    _work(repo)

    result = tp("--json", "done", "T-0009", "--fold-plan")

    assert result.error["code"] == "E_NOT_FOUND"


# --- a failed amend ----------------------------------------------------------------------------


@needs_git
def test_a_failed_amend_leaves_the_task_done_and_the_plan_staged(tp: Runner, repo: Path) -> None:
    head = _work(repo)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(
        "#!/bin/sh\necho rejected by hook >&2\nexit 1\n", encoding="utf-8", newline="\n"
    )
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    result = tp("--json", "done", "T-0001", "--fold-plan")

    assert result.code == 0, result.err
    assert "folded_into" not in result.data
    assert _warning_codes(result.data) == ["plan-uncommitted"]
    message = result.data["warnings"][0]["message"]
    assert "rejected by hook" in message
    assert "git commit --amend --no-edit" in message
    assert tp("--json", "show", "T-0001").data["status"] == "done"
    assert git(repo, "rev-parse", "HEAD") == head
    assert ".plan/tasks.jsonl" in _staged(repo)
