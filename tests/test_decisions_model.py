"""The decision record on a question: its fields, its rules, where it stands, and its feature."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from taskplan.decisions import DecisionState, in_force, state_of, task_decisions, waits_on_owner
from taskplan.features import data_features_used
from taskplan.models import Question, Task
from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
OPTIONS = [
    {"key": "a", "label": "Stuck first", "cost": "already built"},
    {"key": "b", "label": "Yours first"},
]


def _question(**fields: object) -> Question:
    """Return question 1 with `fields`."""
    data: dict[str, object] = {"n": 1, "ts": STAMP, "actor": "claude", "text": "Which first?"}
    data.update(fields)
    return Question.model_validate(data)


def _decision(**fields: object) -> Question:
    """Return a provisional decision recommending `a`, with `fields`."""
    data: dict[str, object] = {"options": OPTIONS, "recommended": "a", "mode": "provisional"}
    data.update(fields)
    return _question(**data)


def _task(*questions: Question) -> Task:
    """Return T-0001 carrying `questions`."""
    return Task.model_validate({
        "id": "T-0001",
        "title": "One",
        "created_at": STAMP,
        "updated_at": STAMP,
        "questions": [question.model_dump() for question in questions],
    })


def test_a_free_text_question_is_written_as_before() -> None:
    dumped = _question(answer="half up").model_dump(mode="json")
    assert set(dumped) == {"n", "ts", "actor", "text", "answer", "answered_at", "answered_by"}


def test_a_decision_round_trips_with_its_fields() -> None:
    decision = _decision(context="Red means broken")
    dumped = decision.model_dump(mode="json")
    assert dumped["options"][1] == {"key": "b", "label": "Yours first"}
    assert dumped["mode"] == "provisional"
    assert "delegated" not in dumped
    assert Question.model_validate(dumped) == decision


@pytest.mark.parametrize(
    "fields",
    [
        {"options": OPTIONS[:1]},
        {"options": [*OPTIONS, {"key": "c", "label": "C"}, {"key": "d", "label": "D"}]},
        {"options": [OPTIONS[1], OPTIONS[0]]},
        {"recommended": "c"},
        {"recommended": None},
        {"mode": None},
        {"resolution": {"ts": STAMP, "by": "tim", "via": "owner", "choice": "z"}},
        {"resolution": {"ts": STAMP, "by": "tim", "via": "custom", "choice": "a"}},
    ],
)
def test_an_inconsistent_decision_is_refused(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _decision(**fields)


def test_a_free_text_question_carries_no_decision_fields() -> None:
    with pytest.raises(ValidationError):
        _question(recommended="a")


def test_a_blocking_decision_may_have_no_recommendation() -> None:
    decision = _decision(mode="blocking", recommended=None)
    assert in_force(decision) is None


def test_where_a_decision_stands() -> None:
    waiting = _decision()
    delegated = _decision(delegated={"ts": STAMP, "by": "tim"})
    settled = _decision(
        answer="b: Yours first",
        resolution={"ts": STAMP, "by": "tim", "via": "owner", "choice": "b"},
    )
    assert [state_of(item) for item in (waiting, delegated, settled)] == [
        DecisionState.waiting,
        DecisionState.delegated,
        DecisionState.settled,
    ]
    assert [waits_on_owner(item) for item in (waiting, delegated, settled)] == [True, False, False]
    assert [in_force(item) for item in (waiting, delegated, settled)] == ["a", "a", "b"]
    assert not waits_on_owner(_question())


def test_task_decisions_skips_free_text_questions() -> None:
    task = _task(_question(), _decision(n=2))
    assert [question.n for question in task_decisions(task)] == [2]


def test_decisions_is_a_registered_data_feature() -> None:
    assert data_features_used([_task(_decision())]) == ["decisions"]
    assert data_features_used([_task(_question())]) == []


def test_a_decision_registers_the_feature_in_the_store(tp: Runner, store_root: Path) -> None:
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    store = Store.at(store_root)
    with store.transaction("tester") as tx:
        task = tx.get("T-0001")
        tx.replace(task.updated({"questions": [_decision()]}), "ask")
    config = (store_root / ".plan" / "config.toml").read_text(encoding="utf-8")
    assert 'features = ["decisions", "status-since"]' in config
    assert tp("check").code == 0
