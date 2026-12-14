"""The TUI's data: one snapshot of every registered project's queue, reloaded one project at a time."""

import os
import shutil
from pathlib import Path

import pytest

from taskplan.board import ClosedProject
from taskplan.registry import REGISTRY_ENV_VAR, Registry, load_registry
from taskplan.tui.data import broken, load_snapshot, project_tree, reload_project, untracked
from taskplan.tui.overview import OVERVIEW_COLUMNS, overview_rows
from taskplan.waits import WaitReader
from tests.helpers import Runner


def _project(tp: Runner, tmp_path: Path, name: str) -> Path:
    """Register an initialised project `name` and return its root."""
    root = tmp_path / "work" / name
    root.mkdir(parents=True)
    assert tp("init", "--root", str(root), "--register", name, "--json").code == 0
    return root


@pytest.fixture
def two(tp: Runner, tmp_path: Path) -> tuple[Path, Path]:
    """Return two registered projects, `api` with a checkpoint and `web` with a human task."""
    api = _project(tp, tmp_path, "api")
    web = _project(tp, tmp_path, "web")
    assert tp("--project", "api", "add", "Review", "--kind", "checkpoint").code == 0
    assert tp("--project", "web", "add", "Rotate", "--owner", "human").code == 0
    return api, web


def _registry() -> Registry:
    """Return the registry the tests' environment points at."""
    return load_registry(Path(os.environ[REGISTRY_ENV_VAR]))


def test_snapshot_merges_every_project(two: tuple[Path, Path]) -> None:
    del two
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    assert sorted(snapshot.projects) == ["api", "web"]
    assert {item.id for item in snapshot.queue.now} == {"api:C-0001", "web:T-0001"}
    assert snapshot.closed == []


def test_snapshot_keeps_unreadable_projects(tp: Runner, tmp_path: Path) -> None:
    root = _project(tp, tmp_path, "api")
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    assert snapshot.projects == {}
    assert [type(one) for one in snapshot.closed] == [ClosedProject]
    assert snapshot.closed[0].name == "api"


def test_reload_project_replaces_one(tp: Runner, two: tuple[Path, Path]) -> None:
    del two
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    assert tp("--project", "web", "add", "Second", "--owner", "human").code == 0
    reloaded = reload_project(snapshot, "web", _registry(), WaitReader())
    assert len(reloaded.projects["web"].tasks) == 2
    assert reloaded.projects["api"] is snapshot.projects["api"]
    assert len(reloaded.queue.now) == 3


def test_project_tree_builds(two: tuple[Path, Path]) -> None:
    del two
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    tree = project_tree(snapshot.projects["api"])
    assert [row.id for row in tree.unparented] == ["C-0001"]


def test_untracked_and_broken_are_told_apart(tp: Runner, tmp_path: Path) -> None:
    bare = _project(tp, tmp_path, "bare")
    shutil.rmtree(bare / ".plan")
    bad = _project(tp, tmp_path, "bad")
    (bad / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    assert untracked(snapshot) == ["bare"]
    assert [project.name for project in broken(snapshot)] == ["bad"]


def test_snapshot_carries_group_and_held(tp: Runner, tmp_path: Path) -> None:
    root = tmp_path / "work" / "api"
    root.mkdir(parents=True)
    assert tp("init", "--root", str(root), "--register", "api", "--group", "svc").code == 0
    config = root / ".plan" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text + 'visibility = "private"\n', encoding="utf-8")
    gone = _project(tp, tmp_path, "gone")
    shutil.rmtree(gone / ".plan")
    assert tp("--project", "api", "add", "Waits").code == 0
    assert tp("--project", "api", "edit", "T-0001", "--add-wait", "gone:T-0001").code == 0
    snapshot = load_snapshot(frozenset(), _registry(), WaitReader())
    project = snapshot.projects["api"]
    assert project.group == "svc"
    assert project.held == frozenset({"T-0001"})
    rows = {row.key: row for row in overview_rows(snapshot)}
    assert rows["api"].cells[OVERVIEW_COLUMNS.index("Held")] == "1"
