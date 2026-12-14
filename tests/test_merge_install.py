"""The merge driver's installation: `.gitattributes`, the clone's git config, and its checks.

`tp init` installs the driver inside a git repository and does nothing outside one; `tp store check` and
the session brief say when `.gitattributes` names a driver the clone lacks. The end-to-end tests
merge two branches of a temporary repository with a real `git merge`, the driver running this
checkout's code (`python -m taskplan`), since the `tp` on PATH may predate `merge-file`.
"""

import shlex
import sys
from pathlib import Path

import pytest

from taskplan.merge_install import (
    DRIVER_COMMAND,
    install_merge_driver,
    missing_drivers,
)
from tests.gitrepo import commit_all, git, give_git_identity, hide_git_config, init_repo, needs_git
from tests.helpers import OK_CMD, Runner

ATTRIBUTES = ".plan/tasks.jsonl  merge=tp-tasks\n.plan/events.jsonl merge=tp-events\n"
EXISTING = "* text=auto eol=lf\n"
CONFIG_KEYS = [
    "merge.tp-tasks.name",
    "merge.tp-tasks.driver",
    "merge.tp-events.name",
    "merge.tp-events.driver",
]
# The driver as this checkout runs it: the test's Python, not whatever `tp` is on PATH.
THIS_CHECKOUT = f"{shlex.quote(Path(sys.executable).as_posix())} -m taskplan merge-file"


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "repo") -> Path:
    """Return a git repository on `main` with one commit, the cwd moved into it."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    repo = tmp_path / name
    repo.mkdir()
    monkeypatch.chdir(repo)
    init_repo(repo)
    return repo


def _config(repo: Path, key: str) -> str:
    """Return a key of the clone's git config, or an empty string when it is unset."""
    return git(repo, "config", "--get", key, check=False)


def _unset_drivers(repo: Path) -> None:
    """Remove both drivers from the clone's git config, as a fresh clone would lack them."""
    for name in ("tp-tasks", "tp-events"):
        git(repo, "config", "--remove-section", f"merge.{name}")


# --- installing -------------------------------------------------------------------------------


@needs_git
def test_init_adds_the_attributes_and_sets_both_drivers(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    (repo / ".gitattributes").write_text(EXISTING, encoding="utf-8")
    result = tp("--json", "init")
    assert result.code == 0, result.err
    assert (repo / ".gitattributes").read_text(encoding="utf-8") == EXISTING + ATTRIBUTES
    assert _config(repo, "merge.tp-tasks.driver") == "tp merge-file tasks %O %A %B"
    assert _config(repo, "merge.tp-events.driver") == "tp merge-file events %O %A %B"
    assert _config(repo, "merge.tp-tasks.name")
    assert _config(repo, "merge.tp-events.name")
    report = result.data["merge_driver"]
    assert report["updated"] == [".gitattributes"]
    assert report["created"] == CONFIG_KEYS
    assert report["unchanged"] == []


@needs_git
def test_init_creates_gitattributes_when_there_is_none(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    result = tp("--json", "init")
    assert (repo / ".gitattributes").read_text(encoding="utf-8") == ATTRIBUTES
    assert result.data["merge_driver"]["created"] == [".gitattributes", *CONFIG_KEYS]


@needs_git
def test_running_init_again_changes_nothing(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    (repo / ".gitattributes").write_text(EXISTING, encoding="utf-8")
    assert tp("init").code == 0
    before = (repo / ".gitattributes").read_bytes()
    config_before = (repo / ".git" / "config").read_bytes()
    again = tp("--json", "init")
    assert (repo / ".gitattributes").read_bytes() == before
    assert (repo / ".git" / "config").read_bytes() == config_before
    report = again.data["merge_driver"]
    assert report["created"] == report["updated"] == []
    assert report["unchanged"] == [".gitattributes", *CONFIG_KEYS]
    assert "nothing to do" in tp("init").out


@needs_git
@pytest.mark.parametrize(
    "form", [["init", "--claude"], ["init", "--refresh"], ["init", "--prefix", "B"]]
)
def test_every_form_of_init_installs_the_driver(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: list[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    result = tp(*form)
    assert result.code == 0, result.err
    assert (repo / ".gitattributes").read_text(encoding="utf-8") == ATTRIBUTES
    assert _config(repo, "merge.tp-tasks.driver") == "tp merge-file tasks %O %A %B"


@needs_git
def test_a_line_already_there_is_not_added_twice(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    (repo / ".gitattributes").write_text(".plan/tasks.jsonl merge=tp-tasks\n", encoding="utf-8")
    assert tp("init").code == 0
    text = (repo / ".gitattributes").read_text(encoding="utf-8")
    assert text == ".plan/tasks.jsonl merge=tp-tasks\n.plan/events.jsonl merge=tp-events\n"


@needs_git
def test_a_store_below_the_top_names_its_own_path(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    root = repo / "services" / "api"
    root.mkdir(parents=True)
    assert tp("--root", str(root), "init").code == 0
    assert not (root / ".gitattributes").exists()
    assert (repo / ".gitattributes").read_text(encoding="utf-8") == (
        "services/api/.plan/tasks.jsonl  merge=tp-tasks\n"
        "services/api/.plan/events.jsonl merge=tp-events\n"
    )
    assert git(repo, "check-attr", "merge", "--", "services/api/.plan/events.jsonl").endswith(
        "merge: tp-events"
    )


@needs_git
def test_a_space_in_the_store_path_still_matches(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    root = repo / "my api"
    root.mkdir()
    assert tp("--root", str(root), "init").code == 0
    assert tp("--root", str(root), "init").code == 0
    lines = (repo / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "my[[:space:]]api/.plan/tasks.jsonl  merge=tp-tasks"
    assert len(lines) == 2, "the second run adds nothing"
    assert git(repo, "check-attr", "merge", "--", "my api/.plan/tasks.jsonl").endswith(
        "merge: tp-tasks"
    )


@needs_git
def test_a_changed_driver_command_is_updated(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    assert tp("init").code == 0
    result = install_merge_driver(repo, "tp2 merge-file")
    assert result is not None
    assert result.updated == ["merge.tp-tasks.driver", "merge.tp-events.driver"]
    assert _config(repo, "merge.tp-events.driver") == "tp2 merge-file events %O %A %B"
    assert DRIVER_COMMAND == "tp merge-file"


def test_outside_git_init_does_nothing_and_says_nothing(tp: Runner, tmp_path: Path) -> None:
    result = tp("--json", "init")
    assert "merge_driver" not in result.data
    assert not (tmp_path / ".gitattributes").exists()
    assert install_merge_driver(tmp_path) is None
    assert missing_drivers(tmp_path) == []


# --- saying it is missing ---------------------------------------------------------------------


@needs_git
def test_check_warns_when_the_clone_lacks_a_named_driver(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    assert tp("init").code == 0
    assert "warnings" not in tp("--json", "check").data
    _unset_drivers(repo)
    assert missing_drivers(repo) == ["tp-events", "tp-tasks"]
    result = tp("--json", "check")
    assert result.code == 0, "a warning never fails the check"
    warnings = result.data["warnings"]
    assert [warning["code"] for warning in warnings] == ["merge-driver-missing"] * 2
    assert {warning["target"] for warning in warnings} == {"tp-tasks", "tp-events"}
    assert all("tp init" in warning["message"] for warning in warnings)
    assert tp("init").code == 0
    assert "warnings" not in tp("--json", "check").data


@needs_git
def test_check_says_nothing_when_gitattributes_names_no_driver(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    assert tp("init").code == 0
    _unset_drivers(repo)
    (repo / ".gitattributes").write_text(EXISTING, encoding="utf-8")
    assert missing_drivers(repo) == []
    assert "warnings" not in tp("--json", "check").data


@needs_git
def test_the_session_brief_names_tp_init_when_a_driver_is_missing(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    assert tp("init").code == 0
    assert "merge driver" not in tp("hook", "session-start").out
    _unset_drivers(repo)
    brief = tp("hook", "session-start").out
    lines = [line for line in brief.splitlines() if "merge driver" in line]
    assert len(lines) == 1
    assert "tp-events, tp-tasks" in lines[0]
    assert "`tp init`" in lines[0]


# --- merging for real -------------------------------------------------------------------------


def _add(tp: Runner, title: str) -> str:
    """Add a task with a passing verify command and return its id."""
    result = tp("--json", "add", title, "--verify", OK_CMD)
    assert result.code == 0, result.err
    return result.data["id"]


def _close(tp: Runner, task_id: str) -> None:
    """Start the task and mark it done."""
    assert tp("start", task_id).code == 0
    result = tp("done", task_id)
    assert result.code == 0, result.err


def _work_on_branch(tp: Runner, repo: Path, branch: str, close: str) -> str:
    """On a new branch from `main`: add a task, note two tasks, close `close`; commit; return the id."""
    git(repo, "switch", "-q", "-c", branch, "main")
    added = _add(tp, f"Work on {branch}")
    assert tp("note", "T-0001", f"seen on {branch}").code == 0
    assert tp("note", added, f"started on {branch}").code == 0
    _close(tp, close)
    commit_all(repo, f"chore: plan work on {branch}")
    return added


def _branched_repo(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a repository whose `left` and `right` branches each changed the plan."""
    repo = _repo(tmp_path, monkeypatch)
    assert tp("init").code == 0
    assert install_merge_driver(repo, THIS_CHECKOUT) is not None
    for title in ("Shared", "Left closes", "Right closes"):
        _add(tp, title)
    commit_all(repo, "chore: start the plan")
    _work_on_branch(tp, repo, "left", "T-0002")
    _work_on_branch(tp, repo, "right", "T-0003")
    git(repo, "switch", "-q", "left")
    return repo


def _merge(repo: Path) -> int:
    """Merge `right` into the checked-out branch; return git's exit code."""
    git(repo, "merge", "--no-edit", "right", check=False)
    unmerged = git(repo, "diff", "--name-only", "--diff-filter=U")
    return 1 if unmerged else 0


@needs_git
def test_two_branches_merge_with_no_conflict_in_the_plan(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _branched_repo(tp, tmp_path, monkeypatch)
    assert _merge(repo) == 0
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "log", "-1", "--format=%p").count(" ") == 1, "a merge commit"
    for name in ("tasks.jsonl", "events.jsonl"):
        assert "<<<<<<<" not in (repo / ".plan" / name).read_text(encoding="utf-8")
    check = tp("--json", "check")
    assert check.code == 0, check.out
    assert check.data["tasks"] == 5
    assert tp("--json", "show", "T-0002").data["status"] == "done"
    assert tp("--json", "show", "T-0003").data["status"] == "done"
    for added in ("T-0004", "T-0005"):
        assert tp("--json", "show", added).data["status"] == "todo"
    notes = [note["text"] for note in tp("--json", "show", "T-0001").data["notes"]]
    assert "seen on left" in notes
    assert "seen on right" in notes
    merged_events = (repo / ".plan" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    sides = git(repo, "show", "HEAD^1:.plan/events.jsonl") + "\n"
    sides += git(repo, "show", "right:.plan/events.jsonl")
    assert set(merged_events) == set(sides.splitlines()), "every event of both sides, no other"
    assert len(merged_events) == len(set(merged_events)), "without duplicates"


@needs_git
def test_without_the_driver_git_falls_back_to_a_text_merge(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _branched_repo(tp, tmp_path, monkeypatch)
    _unset_drivers(repo)
    assert _merge(repo) == 1
    conflicted = git(repo, "diff", "--name-only", "--diff-filter=U").splitlines()
    assert ".plan/tasks.jsonl" in conflicted
