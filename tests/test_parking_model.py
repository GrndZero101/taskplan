"""Parked tasks in the model: the record, the Parked milestone, readiness, state and progress.

The commands that park and unpark come later (test_parking.py); these tests set the record
through the store or on a task directly, so they hold whatever command sets it.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from taskplan.docs import DocStore
from taskplan.feature_line import read_features
from taskplan.features import data_features_used
from taskplan.gate import GatePolicy, requires_verify
from taskplan.inbox import ensure_inbox, ensure_parked
from taskplan.models import Kind, Parked, Status, Task
from taskplan.parked import (
    PARKED_TAG,
    find_parked,
    is_parked,
    is_parked_milestone,
    parked_dependencies,
    unparked_dependents,
)
from taskplan.progress import project_progress
from taskplan.store import Store
from taskplan.taskstate import State, frontier, state_of
from taskplan.transitions import is_ready
from tests.helpers import OK_CMD, FixedClock, Runner

STAMP = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
PARKED = Parked(ts=STAMP, reason="later", from_parent="M-0001")


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; an `M-` id is a milestone, a `C-` id a checkpoint."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    if task_id.startswith("C-"):
        data["kind"] = Kind.checkpoint
    data.update(fields)
    return Task.model_validate(data)


def _store(*tasks: Task) -> dict[str, Task]:
    """Return `tasks` keyed by id, as the store loads them."""
    return {task.id: task for task in tasks}


def _holding() -> Task:
    """Return a Parked milestone, M-0009."""
    return _task("M-0009", title="Parked", tags=[PARKED_TAG])


def test_an_unparked_task_serialises_without_the_field() -> None:
    assert "parked" not in _task("T-0001").model_dump()


def test_a_parked_record_serialises_only_what_is_set() -> None:
    bare = _task("T-0001", parked=Parked(ts=STAMP)).model_dump()
    assert set(bare["parked"]) == {"ts"}
    full = _task("T-0001", parked=PARKED).model_dump()
    assert full["parked"]["reason"] == "later"
    assert full["parked"]["from_parent"] == "M-0001"


@pytest.mark.parametrize("kind", [Kind.milestone, Kind.checkpoint])
def test_only_work_can_be_parked(kind: Kind) -> None:
    with pytest.raises(ValidationError, match="cannot be parked"):
        _task("T-0001", kind=kind, parked=PARKED)


def test_a_parked_task_is_todo() -> None:
    with pytest.raises(ValidationError, match="a parked task is todo"):
        _task("T-0001", status=Status.doing, parked=PARKED)


def test_a_parked_task_is_never_ready_nor_in_a_frontier() -> None:
    tasks = _store(_holding(), _task("T-0001", parent="M-0009", parked=PARKED))
    task = tasks["T-0001"]
    assert is_parked(task)
    assert not is_ready(task, tasks)
    assert state_of(task, tasks) is State.parked
    assert frontier(["T-0001"], tasks, frozenset()).is_empty()


def test_a_parked_owner_task_is_parked_not_yours() -> None:
    task = _task("T-0001", owner="human", parked=PARKED)
    assert state_of(task, _store(task)) is State.parked


def test_progress_leaves_parked_work_and_the_parked_milestone_out() -> None:
    tasks = _store(
        _task("M-0001", status=Status.done),
        _task("T-0001", parent="M-0001", status=Status.done),
        _holding(),
        _task("T-0002", parent="M-0009", parked=PARKED),
        _task("T-0003", parent="M-0009", parked=PARKED),
    )
    progress = project_progress(tasks)
    assert (progress.done, progress.total, progress.percent) == (1, 1, 100)
    assert progress.parked == 2
    assert (progress.milestones.done, progress.milestones.total) == (1, 1)


def test_the_parked_milestone_is_never_ready_even_when_empty() -> None:
    tasks = _store(_holding())
    assert not is_ready(tasks["M-0009"], tasks)
    assert state_of(tasks["M-0009"], tasks) is State.parked


def test_the_parked_milestone_needs_no_verify() -> None:
    policy = GatePolicy(require_verify=True)
    assert is_parked_milestone(_holding())
    assert not requires_verify(_holding(), policy)
    assert requires_verify(_task("M-0001"), policy)


def test_find_parked_picks_the_open_one_with_the_lowest_id() -> None:
    later = _task("M-0012", title="Parked", tags=[PARKED_TAG])
    closed = _task("M-0002", title="Parked", tags=[PARKED_TAG], status=Status.cancelled)
    found = find_parked(_store(later, _holding(), closed))
    assert found is not None
    assert found.id == "M-0009"


def test_dependents_and_dependencies_name_the_two_sides_of_the_rule() -> None:
    tasks = _store(
        _task("T-0001", parked=PARKED),
        _task("T-0002", depends_on=["T-0001"]),
        _task("T-0003", depends_on=["T-0001"], parked=PARKED),
        _task("T-0004", depends_on=["T-0001"], status=Status.cancelled),
    )
    assert unparked_dependents("T-0001", tasks) == ["T-0002"]
    assert parked_dependencies(tasks["T-0002"], tasks) == ["T-0001"]


def test_parked_is_a_registered_data_feature() -> None:
    assert data_features_used([_task("T-0001", parked=PARKED)]) == ["parked"]
    assert data_features_used([_task("T-0001")]) == []


def _park_directly(root: Path, task_id: str) -> None:
    """Park `task_id` under the Parked milestone through a store transaction."""
    store = Store.at(root)
    clock = FixedClock()
    with store.transaction("tester", clock) as tx:
        holding = ensure_parked(tx, "M", DocStore(store.paths.docs), clock)
        task = tx.get(task_id)
        record = Parked(ts=STAMP, reason="later", from_parent=task.parent)
        tx.replace(task.updated({"parent": holding.id, "parked": record}), "park")


def test_a_parked_task_registers_the_feature_and_creates_the_milestone_once(
    tp: Runner, store_root: Path
) -> None:
    tp("add", "One", "--verify", OK_CMD)
    tp("add", "Two", "--verify", OK_CMD)
    _park_directly(store_root, "T-0001")
    _park_directly(store_root, "T-0002")
    assert read_features(store_root / ".plan" / "config.toml") == ["parked", "status-since"]
    listed = tp("--json", "--full", "list").data
    holding = [item for item in listed if PARKED_TAG in item["tags"]]
    assert len(holding) == 1
    assert {item["parent"] for item in listed if item["id"].startswith("T-")} == {holding[0]["id"]}


def test_the_parked_milestone_is_apart_from_the_inbox(store_root: Path) -> None:
    store = Store.at(store_root)
    clock = FixedClock()
    with store.transaction("tester", clock) as tx:
        docs = DocStore(store.paths.docs)
        inbox = ensure_inbox(tx, "M", docs, clock)
        holding = ensure_parked(tx, "M", docs, clock)
    assert inbox.id != holding.id
    assert holding.title == "Parked"
