"""One state per task (`taskstate.state_of`) and the frontier walk behind a refusal."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.models import Kind, Status, Task
from taskplan.taskstate import Frontier, State, frontier, frontier_text, state_of
from taskplan.transitions import is_ready
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
HELD = {"T-0009": ["api:T-0012"]}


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


def _store(*tasks: Task) -> dict[str, Task]:
    """Index `tasks` by id."""
    return {task.id: task for task in tasks}


def _every_state() -> dict[str, Task]:
    """Return a store with one task in each state, and two human-owned edge cases."""
    return _store(
        _task("T-0001", status=Status.done),
        _task("T-0002", status=Status.cancelled),
        _task("T-0003", status=Status.blocked, blocked_reason="decide", needs_decision=True),
        _task("T-0004", status=Status.blocked, blocked_reason="vendor"),
        _task("T-0005", depends_on=["T-0002"]),
        _task("T-0006", status=Status.doing, owner="human"),
        _task("T-0007", status=Status.doing),
        _task("C-0001", depends_on=["T-0001"]),
        _task("T-0008", depends_on=["T-0007"]),
        _task("T-0009", waits_on=["api:T-0012"]),
        _task("T-0010", owner="human"),
        _task("T-0011"),
        _task("T-0012", owner="human", depends_on=["T-0007"]),
    )


def test_state_table() -> None:
    tasks = _every_state()
    states = {task_id: str(state_of(task, tasks, HELD)) for task_id, task in tasks.items()}
    assert states == {
        "T-0001": "done",
        "T-0002": "cancelled",
        "T-0003": "needs_decision",
        "T-0004": "blocked",
        "T-0005": "stuck",
        "T-0006": "human",
        "T-0007": "doing",
        "C-0001": "awaiting_approval",
        "T-0008": "waiting",
        "T-0009": "held",
        "T-0010": "human",
        "T-0011": "ready",
        "T-0012": "waiting",
    }


def test_ready_state_matches_is_ready() -> None:
    tasks = _every_state()
    for task in tasks.values():
        assert (state_of(task, tasks, HELD) is State.ready) == is_ready(task, tasks, HELD)


def _spec_example() -> dict[str, Task]:
    """Return the spec's refusal: T-0003 waits on three checkpoints and two agent tasks."""
    deps = ["C-0001", "C-0002", "C-0003", "T-0001", "T-0002"]
    return _store(
        _task("C-0001"),
        _task("C-0002"),
        _task("C-0003"),
        _task("T-0001"),
        _task("T-0002"),
        _task("T-0003", depends_on=deps),
        _task("C-0004", depends_on=["T-0003"]),
    )


def test_frontier_spec_example() -> None:
    found = frontier(["T-0003"], _spec_example(), frozenset())
    assert found == Frontier(yours=["C-0001", "C-0002", "C-0003"], agent=["T-0001", "T-0002"])
    expected = "C-0001, C-0002, C-0003 (yours, ready now) and T-0001, T-0002 (agent)"
    assert frontier_text(found, {}) == expected


def test_frontier_text_names_every_bucket() -> None:
    found = Frontier(blocked=["T-0004"], stuck=["T-0005"], held=["T-0009"])
    text = frontier_text(found, HELD)
    assert text == "T-0004 (blocked), T-0005 (stuck) and T-0009 (waits on api:T-0012)"


def test_needs_decision_stops_the_walk() -> None:
    tasks = _store(
        _task("T-0001"),
        _task("T-0002", depends_on=["T-0001"], status=Status.blocked, blocked_reason="q"),
    )
    tasks["T-0002"] = tasks["T-0002"].updated({"needs_decision": True})
    assert frontier(["T-0002"], tasks, frozenset()) == Frontier(yours=["T-0002"])


def test_milestone_is_walked_through() -> None:
    tasks = _store(_task("M-0001"), _task("T-0001", parent="M-0001"))
    assert frontier(["M-0001"], tasks, frozenset()) == Frontier(agent=["T-0001"])
    tasks["T-0001"] = tasks["T-0001"].updated({"status": Status.done})
    assert frontier(["M-0001"], tasks, frozenset()) == Frontier(agent=["M-0001"])


def test_dangling_dependency() -> None:
    tasks = _store(_task("T-0001", depends_on=["T-0404"]))
    assert state_of(tasks["T-0001"], tasks) is State.waiting
    assert frontier(["T-0001"], tasks, frozenset()).is_empty()


def test_walk_visits_once() -> None:
    tasks = _store(
        _task("M-0001", depends_on=["T-0001"]),
        _task("T-0001", parent="M-0001", depends_on=["T-0002"]),
        _task("T-0002"),
        _task("T-0003", depends_on=["T-0002", "T-0001", "M-0001"]),
    )
    assert frontier(["T-0003", "M-0001"], tasks, frozenset()) == Frontier(agent=["T-0002"])


def test_long_chain_no_recursion() -> None:
    links = [_task(f"T-{n:04d}", depends_on=[f"T-{n - 1:04d}"]) for n in range(2, 3001)]
    tasks = _store(_task("T-0001"), *links)
    assert frontier(["T-3000"], tasks, frozenset()) == Frontier(agent=["T-0001"])


def test_status_and_next_report_human_owned(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_JSON", "1")
    tp("add", "Plug in the NAS", "--owner", "human")
    assert tp("status").data["human_owned"] == ["T-0001"]
    assert tp("next").error["details"]["human_owned"] == ["T-0001"]
    assert "yours: 1" in tp("--no-json", "status").out
