"""What the owner's open items hold back: `owner_items` and `behind_owner`."""

from datetime import UTC, datetime

from taskplan.frees import behind_owner, owner_items
from taskplan.models import Kind, Owner, Status, Task

STAMP = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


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
    """Return `tasks` keyed by id, as the store loads them."""
    return {task.id: task for task in tasks}


def test_owner_items_are_open_checkpoints_and_human_tasks() -> None:
    tasks = _store(
        _task("C-0001"),
        _task("C-0002", status=Status.done),
        _task("T-0001", owner=Owner.human),
        _task("T-0002"),
    )
    assert owner_items(tasks) == ["C-0001", "T-0001"]


def test_behind_owner_counts_each_waiting_task_once() -> None:
    tasks = _store(
        _task("C-0001"),
        _task("T-0001", owner=Owner.human),
        _task("T-0002", depends_on=["C-0001", "T-0001"]),
        _task("T-0003", depends_on=["T-0002"]),
        _task("T-0004"),
    )
    assert behind_owner(tasks) == 2


def test_an_owner_item_behind_another_is_not_counted() -> None:
    tasks = _store(
        _task("C-0001"),
        _task("T-0001", owner=Owner.human, depends_on=["C-0001"]),
        _task("T-0002", depends_on=["T-0001"]),
    )
    assert behind_owner(tasks) == 1


def test_a_milestone_is_walked_through_but_not_counted() -> None:
    tasks = _store(
        _task("M-0001"),
        _task("C-0001", parent="M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", depends_on=["M-0001"]),
    )
    assert behind_owner(tasks) == 1


def test_nothing_is_behind_an_owner_with_nothing_open() -> None:
    tasks = _store(
        _task("C-0001", status=Status.done),
        _task("T-0001", depends_on=["C-0001"]),
    )
    assert behind_owner(tasks) == 0
