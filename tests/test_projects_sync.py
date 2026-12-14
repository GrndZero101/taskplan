"""T-0129: `tp projects sync` fetches every registered project and reports where each stands.

T-0130 adds `--pull`, which fast-forwards, and T-0131 `--push`, which pushes, never forcing.

Each test builds real repositories under `tmp_path`: a bare "upstream" per project and a clone
registered with `tp projects add`. A second clone pushes to the upstream, so the fetch has
something to bring. No test touches the network.
"""

import functools
import subprocess
from pathlib import Path
from typing import Any

import pytest

from taskplan.project_pull import pull_row
from taskplan.project_push import push_row
from taskplan.project_sync import ProjectSync, fetch_env, sync_project
from taskplan.registry_check import EntryState
from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git, write
from tests.helpers import Runner

pytestmark = needs_git


@pytest.fixture(autouse=True)
def _plain_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    hide_git_config(monkeypatch, tmp_path)


def _upstream(tmp_path: Path, name: str) -> Path:
    """Return a bare upstream for `name`, holding one commit on main."""
    seed = tmp_path / "seed" / name
    seed.mkdir(parents=True)
    init_repo(seed)
    bare = tmp_path / "upstream" / f"{name}.git"
    bare.parent.mkdir(parents=True, exist_ok=True)
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    return bare


def _clone(bare: Path, where: Path) -> Path:
    where.parent.mkdir(parents=True, exist_ok=True)
    git(where.parent, "clone", "-q", str(bare), where.name)
    return where


def _push_one(bare: Path, tmp_path: Path, name: str) -> None:
    """Push a new commit to `bare` from another clone, so a fetch brings it."""
    other = _clone(bare, tmp_path / "other" / name)
    write(other, "remote.txt")
    commit_all(other, "feat: upstream change")
    git(other, "push", "-q", "origin", "main")


def _register(tp: Runner, name: str, root: Path) -> None:
    result = tp("--json", "projects", "add", name, str(root))
    assert result.code == 0, result.err


def _by_name(projects: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {project["name"]: project for project in projects}


def test_sync_fetches_and_reports_branch_counts_and_dirt(tp: Runner, tmp_path: Path) -> None:
    bare = _upstream(tmp_path, "api")
    api = _clone(bare, tmp_path / "repos" / "api")
    _register(tp, "api", api)
    _push_one(bare, tmp_path, "api")
    write(api, "local.txt")
    commit_all(api, "feat: local change")
    write(api, "scratch.txt")
    result = tp("--json", "projects", "sync")
    assert result.code == 0, result.err
    row = _by_name(result.data["projects"])["api"]
    assert row["outcome"] == "ok"
    assert row["branch"] == "main"
    assert row["upstream"] == "origin/main"
    assert (row["ahead"], row["behind"]) == (1, 1)
    assert row["dirty"] is True
    assert row["reason"] is None


def test_a_clean_project_in_step_reports_zero_counts(tp: Runner, tmp_path: Path) -> None:
    api = _clone(_upstream(tmp_path, "api"), tmp_path / "repos" / "api")
    _register(tp, "api", api)
    row = tp("--json", "projects", "sync").data["projects"][0]
    assert (row["ahead"], row["behind"], row["dirty"]) == (0, 0, False)


def test_problems_are_reported_and_do_not_stop_the_rest(tp: Runner, tmp_path: Path) -> None:
    good = _clone(_upstream(tmp_path, "good"), tmp_path / "repos" / "good")
    lonely = tmp_path / "repos" / "lonely"
    lonely.mkdir(parents=True)
    init_repo(lonely)
    broken = _clone(_upstream(tmp_path, "broken"), tmp_path / "repos" / "broken")
    git(broken, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
    gone = tmp_path / "repos" / "gone"
    gone.mkdir()
    for name, root in (("good", good), ("lonely", lonely), ("broken", broken), ("gone", gone)):
        _register(tp, name, root)
    gone.rmdir()
    result = tp("--json", "projects", "sync")
    assert result.code == 1
    error = result.error
    assert error["code"] == "E_CHECK_FAILED"
    assert error["details"]["failed"] == ["broken"]
    rows = _by_name(error["details"]["projects"])
    assert list(rows) == ["broken", "gone", "good", "lonely"]
    assert rows["broken"]["outcome"] == "failed"
    assert "git fetch failed" in rows["broken"]["reason"]
    assert rows["gone"]["outcome"] == "skipped"
    assert "does not exist" in rows["gone"]["reason"]
    assert rows["lonely"]["outcome"] == "no-upstream"
    assert rows["lonely"]["branch"] == "main"
    assert "no upstream" in rows["lonely"]["reason"]
    assert rows["good"]["outcome"] == "ok"


def test_names_limit_the_run(tp: Runner, tmp_path: Path) -> None:
    for name in ("api", "web", "cli"):
        _register(tp, name, _clone(_upstream(tmp_path, name), tmp_path / "repos" / name))
    data = tp("--json", "projects", "sync", "web", "api").data
    assert [row["name"] for row in data["projects"]] == ["api", "web"]


def test_an_unknown_name_is_refused(tp: Runner, tmp_path: Path) -> None:
    _register(tp, "api", _clone(_upstream(tmp_path, "api"), tmp_path / "repos" / "api"))
    result = tp("--json", "projects", "sync", "nope")
    assert result.code != 0
    assert result.error["code"] == "E_UNKNOWN_PROJECT"


def test_without_json_a_table_goes_to_stdout(tp: Runner, tmp_path: Path) -> None:
    _register(tp, "api", _clone(_upstream(tmp_path, "api"), tmp_path / "repos" / "api"))
    result = tp("--no-json", "projects", "sync")
    assert result.code == 0, result.err
    assert "api" in result.out
    assert "origin/main" in result.out


def test_fetch_env_turns_off_prompts() -> None:
    env = fetch_env({"PATH": "x", "GIT_TERMINAL_PROMPT": "1"})
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]
    assert fetch_env({"GIT_SSH_COMMAND": "mine"})["GIT_SSH_COMMAND"] == "mine"


def _state(root: Path) -> EntryState:
    return EntryState("api", None, str(root), root, exists=True, available=False, error=None)


def _record(
    seen: list[dict[str, Any]], args: list[str], **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    seen.append({"args": args, **kwargs})
    return subprocess.CompletedProcess(args, 1, "", "no")


def _time_out(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    raise subprocess.TimeoutExpired(args, kwargs["timeout"])


def test_the_fetch_gets_the_quiet_env_and_a_timeout(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    run = functools.partial(_record, seen)
    sync_project(_state(tmp_path), environ={}, timeout=7, run=run)
    fetch = seen[0]
    assert fetch["args"][1:] == ["fetch", "--quiet"]
    assert fetch["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert fetch["timeout"] == 7


def test_a_fetch_that_times_out_is_failed(tmp_path: Path) -> None:
    row = sync_project(_state(tmp_path), environ={}, timeout=3, run=_time_out)
    assert row.outcome == "failed"
    assert row.reason == "git fetch timed out after 3s"


def _behind_project(tp: Runner, tmp_path: Path, name: str) -> Path:
    """Register a clean clone of a fresh upstream, then push one commit it lacks."""
    bare = _upstream(tmp_path, name)
    root = _clone(bare, tmp_path / "repos" / name)
    _register(tp, name, root)
    _push_one(bare, tmp_path, name)
    return root


def test_pull_fast_forwards_a_clean_project_that_is_behind(tp: Runner, tmp_path: Path) -> None:
    root = _behind_project(tp, tmp_path, "api")
    result = tp("--json", "projects", "sync", "--pull")
    assert result.code == 0, result.err
    row = result.data["projects"][0]
    assert row["pull"] == "pulled"
    assert row["behind"] == 0
    assert (root / "remote.txt").is_file()
    assert git(root, "rev-parse", "HEAD") == git(root, "rev-parse", "origin/main")


def test_pull_skips_a_dirty_tree_and_leaves_its_files(tp: Runner, tmp_path: Path) -> None:
    root = _behind_project(tp, tmp_path, "api")
    before = git(root, "rev-parse", "HEAD")
    write(root, ".gitignore", "edited\n")
    row = tp("--json", "projects", "sync", "--pull").data["projects"][0]
    assert row["pull"] == "skipped"
    assert row["pull_reason"] == "dirty tree"
    assert row["dirty"] is True
    assert (root / ".gitignore").read_text(encoding="utf-8") == "edited\n"
    assert git(root, "rev-parse", "HEAD") == before
    assert not (root / "remote.txt").exists()


def test_pull_skips_a_diverged_branch(tp: Runner, tmp_path: Path) -> None:
    root = _behind_project(tp, tmp_path, "api")
    write(root, "local.txt")
    local = commit_all(root, "feat: local change")
    row = tp("--json", "projects", "sync", "--pull").data["projects"][0]
    assert row["pull"] == "skipped"
    assert row["pull_reason"] == "diverged: 1 ahead, 1 behind"
    assert git(root, "rev-parse", "HEAD") == local
    assert git(root, "rev-list", "--count", "HEAD") == "2"


def test_pull_reports_a_current_project_and_skips_the_rest(tp: Runner, tmp_path: Path) -> None:
    _register(tp, "fresh", _clone(_upstream(tmp_path, "fresh"), tmp_path / "repos" / "fresh"))
    lonely = tmp_path / "repos" / "lonely"
    lonely.mkdir(parents=True)
    init_repo(lonely)
    _register(tp, "lonely", lonely)
    rows = _by_name(tp("--json", "projects", "sync", "--pull").data["projects"])
    assert rows["fresh"]["pull"] == "current"
    assert rows["fresh"]["pull_reason"] is None
    assert rows["lonely"]["pull"] == "skipped"
    assert "no upstream" in rows["lonely"]["pull_reason"]


def test_without_pull_nothing_moves(tp: Runner, tmp_path: Path) -> None:
    root = _behind_project(tp, tmp_path, "api")
    before = git(root, "rev-parse", "HEAD")
    row = tp("--json", "projects", "sync").data["projects"][0]
    assert row["pull"] is None
    assert row["behind"] == 1
    assert git(root, "rev-parse", "HEAD") == before


def test_the_pull_table_names_each_outcome(tp: Runner, tmp_path: Path) -> None:
    _behind_project(tp, tmp_path, "api")
    result = tp("--no-json", "projects", "sync", "--pull")
    assert result.code == 0, result.err
    assert "Pull" in result.out
    assert "pulled" in result.out


def _refuse(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args, 128, "", "fatal: Not possible to fast-forward")


def test_a_failed_fast_forward_is_reported_failed(tmp_path: Path) -> None:
    row = ProjectSync("api", str(tmp_path), "ok", "main", "origin/main", 0, 2, dirty=False)
    pulled = pull_row(row, run=_refuse)
    assert pulled.pull == "failed"
    assert pulled.pull_reason is not None
    assert "Not possible to fast-forward" in pulled.pull_reason
    assert pulled.behind == 2


def _ahead_project(tp: Runner, tmp_path: Path, name: str) -> tuple[Path, Path]:
    """Register a clone of a fresh upstream with one local commit; return (clone, upstream)."""
    bare = _upstream(tmp_path, name)
    root = _clone(bare, tmp_path / "repos" / name)
    _register(tp, name, root)
    write(root, "local.txt")
    commit_all(root, "feat: local change")
    return root, bare


def test_push_pushes_a_project_that_is_only_ahead(tp: Runner, tmp_path: Path) -> None:
    root, bare = _ahead_project(tp, tmp_path, "api")
    result = tp("--json", "projects", "sync", "--push")
    assert result.code == 0, result.err
    row = result.data["projects"][0]
    assert row["push"] == "pushed"
    assert row["push_reason"] is None
    assert row["ahead"] == 0
    assert git(bare, "rev-parse", "main") == git(root, "rev-parse", "HEAD")


def test_push_skips_a_behind_branch(tp: Runner, tmp_path: Path) -> None:
    _behind_project(tp, tmp_path, "api")
    row = tp("--json", "projects", "sync", "--push").data["projects"][0]
    assert row["push"] == "skipped"
    assert row["push_reason"] == "behind: 1 to pull first"


def test_push_skips_a_diverged_branch_and_leaves_the_upstream(tp: Runner, tmp_path: Path) -> None:
    root, bare = _ahead_project(tp, tmp_path, "api")
    _push_one(bare, tmp_path, "api")
    before = git(bare, "rev-parse", "main")
    row = tp("--json", "projects", "sync", "--push").data["projects"][0]
    assert row["push"] == "skipped"
    assert row["push_reason"] == "diverged: 1 ahead, 1 behind"
    assert git(bare, "rev-parse", "main") == before
    assert git(bare, "rev-parse", "main") != git(root, "rev-parse", "HEAD")


def test_push_reports_a_current_project_and_one_with_no_upstream(
    tp: Runner, tmp_path: Path
) -> None:
    _register(tp, "fresh", _clone(_upstream(tmp_path, "fresh"), tmp_path / "repos" / "fresh"))
    lonely = tmp_path / "repos" / "lonely"
    lonely.mkdir(parents=True)
    init_repo(lonely)
    _register(tp, "lonely", lonely)
    rows = _by_name(tp("--json", "projects", "sync", "--push").data["projects"])
    assert rows["fresh"]["push"] == "current"
    assert rows["lonely"]["push"] == "skipped"
    assert "no upstream" in rows["lonely"]["push_reason"]


def test_pull_then_push_leaves_a_diverged_branch_alone(tp: Runner, tmp_path: Path) -> None:
    root, bare = _ahead_project(tp, tmp_path, "api")
    _push_one(bare, tmp_path, "api")
    local = git(root, "rev-parse", "HEAD")
    row = tp("--json", "projects", "sync", "--pull", "--push").data["projects"][0]
    assert (row["pull"], row["push"]) == ("skipped", "skipped")
    assert git(root, "rev-parse", "HEAD") == local


def test_the_push_table_names_each_outcome(tp: Runner, tmp_path: Path) -> None:
    _ahead_project(tp, tmp_path, "api")
    result = tp("--no-json", "projects", "sync", "--push")
    assert result.code == 0, result.err
    assert "Push" in result.out
    assert "pushed" in result.out


def _record_and_run(
    seen: list[list[str]], args: list[str], **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    seen.append(args)
    return subprocess.run(args, **kwargs)  # noqa: PLW1510, S603 - kwargs carry check=False


def test_a_push_is_never_forced_and_gets_the_quiet_env(tp: Runner, tmp_path: Path) -> None:
    root, bare = _ahead_project(tp, tmp_path, "api")
    seen: list[list[str]] = []
    row = ProjectSync("api", str(root), "ok", "main", "origin/main", 1, 0, dirty=False)
    pushed = push_row(row, environ={}, timeout=9, run=functools.partial(_record_and_run, seen))
    assert pushed.push == "pushed"
    pushes = [args for args in seen if "push" in args]
    assert len(pushes) == 1
    assert pushes[0][1:] == ["push", "--quiet", "origin", "HEAD:refs/heads/main"]
    for flag in pushes[0]:
        assert not flag.startswith("--force")
    assert git(bare, "rev-parse", "main") == git(root, "rev-parse", "HEAD")


_BRANCH_CONFIG = {"branch.main.remote": "origin\n", "branch.main.merge": "refs/heads/main\n"}


def _reject(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    """Answer git config as a tracking branch would, and refuse the push as a race would."""
    if "config" in args:
        return subprocess.CompletedProcess(args, 0, _BRANCH_CONFIG[args[-1]], "")
    return subprocess.CompletedProcess(args, 1, "", "! [rejected] main -> main (fetch first)")


def test_a_rejected_push_is_reported_failed(tmp_path: Path) -> None:
    row = ProjectSync("api", str(tmp_path), "ok", "main", "origin/main", 2, 0, dirty=False)
    pushed = push_row(row, environ={}, run=_reject)
    assert pushed.push == "failed"
    assert pushed.push_reason is not None
    assert "rejected" in pushed.push_reason
    assert pushed.ahead == 2


def test_a_push_that_times_out_is_failed(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    init_repo(root)
    git(root, "config", "branch.main.remote", "origin")
    git(root, "config", "branch.main.merge", "refs/heads/main")
    seen: list[list[str]] = []
    row = ProjectSync("api", str(root), "ok", "main", "origin/main", 1, 0, dirty=False)
    run = functools.partial(_time_out_on_push, seen)
    pushed = push_row(row, environ={}, timeout=4, run=run)
    assert pushed.push == "failed"
    assert pushed.push_reason == "git push timed out after 4s"


def _time_out_on_push(
    seen: list[list[str]], args: list[str], **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    if "push" in args:
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])
    return _record_and_run(seen, args, **kwargs)


def test_a_project_with_no_branch_config_is_skipped(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    init_repo(root)
    row = ProjectSync("api", str(root), "ok", "main", "origin/main", 1, 0, dirty=False)
    pushed = push_row(row, environ={})
    assert pushed.push == "skipped"
    assert pushed.push_reason == "branch.main.remote or .merge is not set"
