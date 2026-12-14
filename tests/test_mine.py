"""`tp mine`: everything waiting on the owner, what frees the most first."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.frees import frees_counts
from taskplan.models import Kind, Status, Task
from taskplan.queue import time_of
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report every command as JSON."""
    monkeypatch.setenv("TP_JSON", "1")


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; a `C-` id is a checkpoint, an `M-` id a milestone."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("C-"):
        data["kind"] = Kind.checkpoint
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    data.update(fields)
    return Task.model_validate(data)


def test_frees_counts() -> None:
    tasks = [
        _task("C-0001"),
        _task("M-0001"),
        _task("T-0001", parent="M-0001", depends_on=["C-0001"]),
        _task("T-0002", parent="M-0001"),
        _task("C-0002", depends_on=["M-0001"]),
        _task("T-0009", depends_on=["M-0001"]),
        _task("T-0005", depends_on=["C-0001"], status=Status.done),
    ]
    counts = frees_counts({task.id: task for task in tasks})
    assert counts["C-0001"] == 4
    assert counts["T-0002"] == 3
    assert counts["T-0009"] == 0


def test_time_of() -> None:
    assert time_of("Plug it in.\n\n**Time:** ~5 min\n\n## Steps\n1. x\n") == "~5 min"
    assert time_of("no time here") is None


def _queue_store(tp: Runner) -> None:
    """Add two checkpoints gating a milestone, a human task, and a checkpoint after agent work."""
    tp("add", "M5e", "--kind", "milestone")
    tp("add", "H1 the NAS is ready", "--kind", "checkpoint")
    tp("add", "H2 platform delivers", "--kind", "checkpoint")
    tp("add", "Wire storage", "--parent", "M-0001", "--dep", "C-0001", "--dep", "C-0002")
    tp("add", "Agent work", "--parent", "M-0001")
    tp("add", "After the milestone", "--dep", "M-0001")
    desc = "Decide on Docker.\n\n**Time:** ~5 min\n"
    tp("add", "Decide: Docker inside?", "--owner", "human", "--desc", desc)
    tp("add", "H5 clients sign in", "--kind", "checkpoint", "--dep", "T-0002")


def test_mine_orders_now_by_frees(tp: Runner, store_root: Path) -> None:
    del store_root
    _queue_store(tp)
    data = tp("mine").data
    now = [(item["id"], item["action"], item["frees"]) for item in data["now"]]
    assert now == [("C-0001", "approve", 3), ("C-0002", "approve", 3), ("T-0004", "do", 0)]
    # Lean output omits a null field, so a missing key reads as null.
    assert data["now"][0].get("milestone") is None
    assert data["now"][0].get("project") is None
    assert data["now"][2]["time"] == "~5 min"
    coming = data["coming_up"]
    assert [item["id"] for item in coming] == ["C-0003"]
    assert coming[0].get("action") is None
    assert coming[0]["frontier"]["agent"] == ["T-0002"]
    assert data["projects"] == []
    assert tp("mine", "--now").data["coming_up"] == []


def test_agent_work_never_appears(tp: Runner, store_root: Path) -> None:
    del store_root
    _queue_store(tp)
    data = tp("mine").data
    ids = {item["id"] for item in [*data["now"], *data["coming_up"]]}
    assert not ids & {"T-0001", "T-0002", "T-0003", "M-0001"}


def test_mine_text(tp: Runner, store_root: Path) -> None:
    del store_root
    _queue_store(tp)
    text = tp("--no-json", "mine").out
    assert "Yours now" in text
    assert "Coming up" in text
    assert "frees 3" in text
    assert "waits on T-0002 (agent)" in text


def _register(tp: Runner, root: Path, name: str, prefix: str) -> None:
    """Create a store at `root` registered as `name`."""
    root.mkdir(parents=True)
    args = ["init", "--root", str(root), "--prefix", prefix, "--register", name]
    assert tp(*args).code == 0


def test_mine_all_projects(tp: Runner, tmp_path: Path) -> None:
    _register(tp, tmp_path / "home", "home", "T")
    _register(tp, tmp_path / "api", "api", "B")
    tp("--project", "home", "add", "Plug in the NAS", "--owner", "human")
    tp("--project", "api", "add", "Review", "--kind", "checkpoint")
    data = tp("mine", "--all-projects").data
    assert [item["id"] for item in data["now"]] == ["api:C-0001", "home:T-0001"]
    assert {item["project"] for item in data["now"]} == {"api", "home"}
    assert all(row["available"] for row in data["projects"])


def test_mine_all_projects_unreadable(tp: Runner, tmp_path: Path) -> None:
    _register(tp, tmp_path / "home", "home", "T")
    tp("--project", "home", "add", "Plug in the NAS", "--owner", "human")
    tp("projects", "add", "gone", str(tmp_path / "gone"))
    result = tp("mine", "--all-projects")
    assert result.code == 0
    rows = {row["name"]: row for row in result.data["projects"]}
    assert rows["gone"]["available"] is False
    assert rows["gone"]["error"]["code"] == "E_PROJECT_UNAVAILABLE"
    assert [item["id"] for item in result.data["now"]] == ["home:T-0001"]
