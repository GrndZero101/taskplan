"""`tp question ask` with options records a decision: provisional by default, or blocking its item."""

import pytest

from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

OPTIONS = ("--option", "Stuck first: already built", "--option", "Yours first: re-order")


def _one(tp: Runner) -> None:
    """Add T-0001."""
    assert tp("add", "One", "--verify", OK_CMD).code == 0


def test_a_provisional_decision_leaves_the_status_alone(tp: Runner) -> None:
    _one(tp)
    result = tp(
        "--json", "--full", "ask", "T-0001", "Which first?", *OPTIONS, "--recommend", "a",
        "--context", "Red should mean broken",
    )  # fmt: skip
    assert result.code == 0, result.out
    data = result.data
    assert data["mode"] == "provisional"
    assert data["recommended"] == "a"
    assert data["context"] == "Red should mean broken"
    assert data["options"] == [
        {"key": "a", "label": "Stuck first", "cost": "already built"},
        {"key": "b", "label": "Yours first", "cost": "re-order"},
    ]
    assert tp("--json", "show", "T-0001").data["status"] == "todo"


def test_an_option_may_have_no_cost(tp: Runner) -> None:
    _one(tp)
    choices = ("--option", "A", "--option", "B", "--recommend", "b")
    data = tp("--json", "--full", "ask", "T-0001", "Which?", *choices).data
    assert data["options"][0] == {"key": "a", "label": "A"}


def test_a_blocking_decision_blocks_its_item_in_the_same_write(tp: Runner) -> None:
    _one(tp)
    result = tp("--json", "--full", "ask", "T-0001", "Which first?", *OPTIONS, "--blocking")
    assert result.code == 0, result.out
    assert result.data["mode"] == "blocking"
    assert "recommended" not in result.data
    shown = tp("--json", "show", "T-0001").data
    assert shown["status"] == "blocked"
    assert shown["needs_decision"] is True
    assert shown["blocked_reason"] == "waits on decision 1: Which first?"


def test_a_blocking_decision_refused_by_the_block_writes_nothing(tp: Runner) -> None:
    _one(tp)
    assert tp("start", "T-0001").code == 0
    assert tp("done", "T-0001").code == 0
    result = tp("--json", "ask", "T-0001", "Which first?", *OPTIONS, "--blocking")
    assert result.code == 1
    assert tp("--json", "show", "T-0001").data.get("questions", []) == []


@pytest.mark.parametrize(
    "args",
    [
        ("--option", "Only one", "--recommend", "a"),
        (*OPTIONS, "--option", "C", "--option", "D", "--recommend", "a"),
        (*OPTIONS, "--recommend", "c"),
        OPTIONS,
        ("--recommend", "a"),
        ("--context", "why"),
        ("--blocking",),
        ("--option", ": cost only", "--option", "B", "--recommend", "a"),
    ],
)
def test_a_decision_that_cannot_be_is_a_usage_error(tp: Runner, args: tuple[str, ...]) -> None:
    _one(tp)
    result = tp("--json", "ask", "T-0001", "Which first?", *args)
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert tp("--json", "show", "T-0001").data.get("questions", []) == []


def test_a_free_text_question_is_unchanged(tp: Runner) -> None:
    _one(tp)
    data = tp("--json", "ask", "T-0001", "Which rounding?").data
    assert "options" not in data
    assert "mode" not in data
