"""M1: the models validate a single record, and the transition table allows exactly what it lists."""

from datetime import UTC, datetime
from itertools import product

import pytest
from pydantic import ValidationError

from taskplan.errors import ErrorCode, TpError
from taskplan.models import Doc, Kind, Status, Task, format_id, id_number, id_sort_key
from taskplan.transitions import ALLOWED, check_transition, is_ready, open_children

STAMP = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)

ALLOWED_PAIRS = {
    (Status.todo, Status.doing),
    (Status.todo, Status.blocked),
    (Status.todo, Status.cancelled),
    (Status.doing, Status.done),
    (Status.doing, Status.blocked),
    (Status.doing, Status.todo),
    (Status.blocked, Status.todo),
    (Status.blocked, Status.doing),
    (Status.blocked, Status.cancelled),
}
EVERY_PAIR = list(product(Status, Status))


def make(task_id: str = "T-0001", **fields: object) -> Task:
    data: dict[str, object] = {
        "id": task_id,
        "title": "A task",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    data.update(fields)
    if data.get("status") == Status.blocked:
        data.setdefault("blocked_reason", "waiting")
    return Task.model_validate(data)


def test_the_table_matches_the_spec() -> None:
    listed: set[tuple[Status, Status]] = set()
    for source, targets in ALLOWED.items():
        listed.update((source, target) for target in targets)
    assert listed - {(Status.done, Status.todo)} == ALLOWED_PAIRS


@pytest.mark.parametrize(("source", "target"), sorted(ALLOWED_PAIRS), ids=str)
def test_every_allowed_transition_passes(source: Status, target: Status) -> None:
    check_transition(make(status=source), target)


@pytest.mark.parametrize(
    ("source", "target"), [pair for pair in EVERY_PAIR if pair not in ALLOWED_PAIRS], ids=str
)
def test_every_other_transition_is_rejected(source: Status, target: Status) -> None:
    with pytest.raises(TpError) as raised:
        check_transition(make(status=source), target)
    assert raised.value.code is ErrorCode.E_TRANSITION
    assert raised.value.exit_code == 1
    assert raised.value.hint


def test_done_returns_to_todo_only_through_reopen() -> None:
    check_transition(make(status=Status.done), Status.todo, via_reopen=True)
    with pytest.raises(TpError):
        check_transition(make(status=Status.done), Status.todo)


def test_reopen_does_not_unlock_other_moves_from_done() -> None:
    with pytest.raises(TpError):
        check_transition(make(status=Status.done), Status.doing, via_reopen=True)


def test_a_blocked_task_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="blocked_reason"):
        Task(id="T-0001", title="x", status=Status.blocked, created_at=STAMP, updated_at=STAMP)


def test_a_title_is_one_line() -> None:
    with pytest.raises(ValidationError, match="one line"):
        make(title="two\nlines")


def test_a_task_cannot_depend_on_itself() -> None:
    with pytest.raises(ValidationError, match="itself"):
        make(depends_on=["T-0001"])


@pytest.mark.parametrize("bad", ["t-001", "T001", "T-", "-001"])
def test_ids_must_look_like_ids(bad: str) -> None:
    with pytest.raises(ValidationError):
        make(task_id=bad)


@pytest.mark.parametrize("priority", [-1, 4])
def test_priority_is_zero_to_three(priority: int) -> None:
    with pytest.raises(ValidationError):
        make(priority=priority)


def test_unknown_fields_survive_a_round_trip() -> None:
    task = Task.model_validate_json(make().model_dump_json()[:-1] + ',"future_field":{"a":1}}')
    assert task.model_dump(mode="json")["future_field"] == {"a": 1}
    assert task.updated({"title": "renamed"}).model_dump()["future_field"] == {"a": 1}


def test_updated_validates_the_result() -> None:
    with pytest.raises(ValidationError):
        make().updated({"priority": 9})


def test_ids_sort_numerically() -> None:
    assert sorted(["T-0010", "T-0002", "T-1000", "M-0001"], key=id_sort_key) == [
        "M-0001",
        "T-0002",
        "T-0010",
        "T-1000",
    ]
    assert format_id("T", 7) == "T-0007"
    assert id_number("T-0042", "T") == 42
    assert id_number("M-0042", "T") is None


def test_three_digit_ids_from_older_stores_still_sort_and_parse() -> None:
    mixed = ["T-0012", "T-001", "T-10000", "T-9999", "T-011"]
    assert sorted(mixed, key=id_sort_key) == ["T-001", "T-011", "T-0012", "T-9999", "T-10000"]
    assert id_number("T-011", "T") == 11
    assert format_id("T", 10000) == "T-10000", "the width is a minimum, not a cap"


def test_ready_needs_todo_done_dependencies_and_closed_children() -> None:
    dep = make("T-0001", status=Status.done)
    task = make("T-0002", depends_on=["T-0001"])
    milestone = make("M-0001", kind=Kind.milestone)
    child = make("T-0003", parent="M-0001")
    tasks = {item.id: item for item in (dep, task, milestone, child)}
    assert is_ready(task, tasks)
    assert not is_ready(milestone, tasks)
    assert open_children(milestone, tasks) == ["T-0003"]
    tasks["T-0001"] = make("T-0001", status=Status.doing)
    assert not is_ready(task, tasks)


def test_a_doc_has_defaults() -> None:
    doc = Doc(id="D-0001", title="Spec", created_at=STAMP, updated_at=STAMP)
    assert doc.kind == "note"
    assert doc.status == "draft"
