"""Ids allocated per clone: the mark in git's common directory, its seeding, and the fallback."""

import json
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path

import pytest
from loguru import logger

from taskplan.config import PROJECT_FIELDS
from taskplan.creating import NewTask, Prefixes, add_tasks
from taskplan.docs import DocStore
from taskplan.init_store import init_store
from taskplan.repo_ids import CloneIds, IdSource, local_ids, locate, seed_marks
from taskplan.store import Store, StorePaths
from tests.gitrepo import commit_all, git, give_git_identity, hide_git_config, init_repo, needs_git
from tests.helpers import Runner


def _repo(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a git repository on `main` holding a committed, empty store; the cwd is moved there."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    init_repo(repo)
    assert tp("init").code == 0
    commit_all(repo, "chore: start the plan")
    return repo


def _add(tp: Runner, root: Path, title: str) -> str:
    """Add a task to the store under `root` and return its id."""
    result = tp("--json", "--root", str(root), "add", title)
    assert result.code == 0, result.err
    return result.data["id"]


def _mark_file(repo: Path) -> Path:
    """Return the mark file of the clone holding `repo`."""
    return repo / ".git" / "taskplan" / "ids.json"


def _marks(repo: Path) -> dict[str, int]:
    """Return the marks the clone holds for the store at the top of `repo`."""
    data = json.loads(_mark_file(repo).read_text(encoding="utf-8"))
    return data["stores"][".plan/"]


class _Counting:
    """An id source that counts the calls it passes on to another."""

    def __init__(self, inner: IdSource) -> None:
        """Pass every call on to `inner`."""
        self.inner = inner
        self.calls: list[list[str]] = []

    def reserve(self, prefixes: Sequence[str], existing: Iterable[str]) -> list[str]:
        """Record the call, then reserve through the inner source."""
        self.calls.append(list(prefixes))
        return self.inner.reserve(prefixes, existing)

    def preview(self) -> IdSource:
        """Return the inner source's preview."""
        return self.inner.preview()


# --- numbering --------------------------------------------------------------------------------


def test_local_ids_number_each_prefix_past_the_store() -> None:
    existing = ["T-0002", "M-0001", "T-001"]
    assert local_ids(["T", "T", "M", "C"], existing) == ["T-0003", "T-0004", "M-0002", "C-0001"]
    assert local_ids([], existing) == []


# --- outside git ------------------------------------------------------------------------------


def test_outside_a_git_repository_ids_are_allocated_as_before(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert locate(store_root) is None
    assert _add(tp, store_root, "One") == "T-0001"
    assert _add(tp, store_root, "Two") == "T-0002"
    ids = CloneIds(store_root)
    assert ids.reserve(["T"], ["T-0002"]) == ["T-0003"]
    assert ids.reserve(["T"], ["T-0002"]) == ["T-0003"], "nothing is recorded outside git"
    assert not list(tmp_path.rglob("ids.json"))


@needs_git
def test_without_git_installed_ids_are_allocated_as_before(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    assert shutil.which("git") is None
    assert CloneIds(repo).reserve(["T"], ["T-0004"]) == ["T-0005"]
    assert not _mark_file(repo).exists()


# --- worktrees and branches -------------------------------------------------------------------


@needs_git
def test_two_worktrees_of_one_clone_get_different_ids(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    assert _add(tp, repo, "One") == "T-0001"
    assert _add(tp, other, "Two") == "T-0002"
    assert _add(tp, repo, "Three") == "T-0003"
    assert _marks(repo) == {"T": 3}


@needs_git
def test_docs_and_runs_are_numbered_per_clone(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    first = tp("--json", "--root", str(repo), "doc", "new", "Spec")
    second = tp("--json", "--root", str(other), "doc", "new", "Spec")
    assert (first.data["id"], second.data["id"]) == ("D-0001", "D-0002")
    started = tp("--json", "--root", str(repo), "run", "start")
    again = tp("--json", "--root", str(other), "run", "start")
    assert (started.data["id"], again.data["id"]) == ("R-0001", "R-0002")


@needs_git
def test_a_branch_cut_before_another_added_tasks_allocates_past_them(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    git(repo, "branch", "early")
    assert _add(tp, repo, "One") == "T-0001"
    assert _add(tp, repo, "Two") == "T-0002"
    commit_all(repo, "chore(plan): add two")
    git(repo, "switch", "-q", "early")
    assert _add(tp, repo, "Three") == "T-0003"


@needs_git
def test_without_a_mark_it_is_seeded_from_local_branch_tips(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    git(repo, "branch", "early")
    assert tp("add", "Core", "--kind", "milestone").code == 0
    assert _add(tp, repo, "One") == "T-0001"
    assert _add(tp, repo, "Two") == "T-0002"
    commit_all(repo, "chore(plan): add two")
    _mark_file(repo).unlink()
    git(repo, "switch", "-q", "early")
    assert _add(tp, repo, "Three") == "T-0003"
    assert _marks(repo) == {"M": 1, "T": 3}


@needs_git
def test_without_a_mark_it_is_seeded_from_every_worktree_on_disk(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    for title in ("One", "Two", "Three"):
        _add(tp, other, title)
    _mark_file(repo).unlink()
    assert _add(tp, repo, "Four") == "T-0004", "the worktree's uncommitted tasks count"


@needs_git
def test_an_unreadable_source_is_logged_and_skipped(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    git(repo, "switch", "-q", "--orphan", "bare")
    git(repo, "commit", "-q", "--allow-empty", "-m", "chore: no plan here")
    git(repo, "switch", "-q", "main")
    gone = tmp_path / "gone"
    git(repo, "worktree", "add", "-q", "-b", "gone", str(gone))
    shutil.rmtree(gone)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    _add(tp, other, "One")
    tasks = other / ".plan" / "tasks.jsonl"
    tasks.write_text(tasks.read_text(encoding="utf-8") + "{not json\n", encoding="utf-8")
    messages: list[str] = []
    logger.add(messages.append, level="INFO", format="{message}")
    clone = locate(repo)
    assert clone is not None
    assert seed_marks(clone) == {"T": 1}
    logged = "".join(messages)
    assert "refs/heads/bare:.plan/tasks.jsonl" in logged
    assert str(gone) in logged or gone.name in logged
    assert "not JSON" in logged


@needs_git
def test_a_corrupt_mark_file_is_seeded_afresh(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    assert _add(tp, repo, "One") == "T-0001"
    commit_all(repo, "chore(plan): add one")
    _mark_file(repo).write_text("{broken", encoding="utf-8")
    assert _add(tp, repo, "Two") == "T-0002"
    assert _marks(repo) == {"T": 2}


# --- bulk, dry runs ---------------------------------------------------------------------------


@needs_git
def test_a_bulk_file_reserves_its_ids_under_one_lock(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    _mark_file(repo).parent.mkdir(parents=True)
    _mark_file(repo).write_text(
        json.dumps({"version": 1, "stores": {".plan/": {"T": 7, "M": 2}}}), encoding="utf-8"
    )
    counting = _Counting(CloneIds(repo))
    store = Store(StorePaths.for_root(repo))
    store.ids = counting
    items = [
        NewTask(title="Core", kind="milestone", key="core"),
        NewTask(title="One", parent="core"),
        NewTask(title="Two", parent="core", depends_on=["T-0008"]),
    ]
    with store.transaction("tester") as tx:
        created = add_tasks(tx, items, Prefixes(), DocStore(store.paths.docs))
    assert [task.id for task in created] == ["M-0003", "T-0008", "T-0009"]
    assert counting.calls == [["M", "T", "T"]]
    assert _marks(repo) == {"M": 3, "T": 9}


@needs_git
def test_tp_add_from_file_moves_the_mark_past_the_whole_block(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    bulk = tmp_path / "bulk.json"
    bulk.write_text(json.dumps([{"title": "One"}, {"title": "Two"}]), encoding="utf-8")
    result = tp("--json", "add", "--from-file", str(bulk))
    assert result.code == 0, result.err
    assert [task["id"] for task in result.data["created"]] == ["T-0001", "T-0002"]
    assert _marks(repo) == {"T": 2}


@needs_git
def test_a_preview_numbers_past_the_mark_and_records_nothing(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tp, tmp_path, monkeypatch)
    assert _add(tp, repo, "One") == "T-0001"
    preview = CloneIds(repo).preview()
    assert preview.reserve(["T"], []) == ["T-0002"]
    assert preview.reserve(["T"], []) == ["T-0002"]
    assert _marks(repo) == {"T": 1}


def test_a_store_outside_git_keeps_its_own_numbering(tmp_path: Path) -> None:
    init_store(tmp_path, None, PROJECT_FIELDS)
    store = Store.at(tmp_path)
    with store.transaction("tester") as tx:
        assert tx.allocate_ids(["T", "M", "T"]) == ["T-0001", "M-0001", "T-0002"]
