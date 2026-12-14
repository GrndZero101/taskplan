"""`tp question decide` and `tp question answer` settle a decision, hand it to the agent, and unblock its item."""

import pytest

from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

OPTIONS = ("--option", "Stuck first: already built", "--option", "Yours first: re-order")


def _decision(tp: Runner, *extra: str) -> None:
    """Add T-0001 and record decision 1 on it, recommending a unless `extra` says otherwise."""
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    args = extra or ("--recommend", "a")
    assert tp("ask", "T-0001", "Which first?", *OPTIONS, *args).code == 0


def _question(tp: Runner) -> dict:
    """Return decision 1 of T-0001 as stored."""
    return tp("--json", "show", "T-0001").data["questions"][0]


def test_the_owner_picks_an_option(tp: Runner) -> None:
    _decision(tp)
    result = tp("--json", "decide", "T-0001", "1", "b", "--note", "yellow reads first")
    assert result.code == 0, result.out
    question = _question(tp)
    assert question["answer"] == "b: Yours first"
    resolution = question["resolution"]
    assert (resolution["via"], resolution["choice"]) == ("owner", "b")
    assert resolution["note"] == "yellow reads first"
    assert result.data["unblocked"] is False


def test_as_recommended_settles_on_the_recommendation(tp: Runner) -> None:
    _decision(tp)
    assert tp("decide", "T-0001", "1", "--recommended").code == 0
    question = _question(tp)
    assert (question["resolution"]["via"], question["answer"]) == ("recommended", "a: Stuck first")


def test_handing_to_the_agent_leaves_it_open_until_the_agent_says_why(tp: Runner) -> None:
    _decision(tp)
    assert tp("decide", "T-0001", "1", "--agent").code == 0
    question = _question(tp)
    assert question["answer"] is None
    assert "delegated" in question
    refused = tp("--json", "decide", "T-0001", "1", "a")
    assert refused.code == 1
    assert "--note" in refused.error["message"]
    assert tp("decide", "T-0001", "1", "a", "--note", "cheaper").code == 0
    resolution = _question(tp)["resolution"]
    assert (resolution["via"], resolution["note"]) == ("agent", "cheaper")


def test_settling_a_blocking_decision_unblocks_its_item(tp: Runner) -> None:
    _decision(tp, "--blocking")
    result = tp("--json", "decide", "T-0001", "1", "b")
    assert result.data["unblocked"] is True
    shown = tp("--json", "show", "T-0001").data
    assert shown["status"] == "todo"
    assert shown.get("needs_decision", False) is False


def test_handing_a_blocking_decision_to_the_agent_unblocks_it_too(tp: Runner) -> None:
    _decision(tp, "--blocking")
    assert tp("--json", "decide", "T-0001", "1", "--agent").data["unblocked"] is True
    assert tp("--json", "show", "T-0001").data["status"] == "todo"


def test_an_item_stays_blocked_while_another_decision_waits(tp: Runner) -> None:
    _decision(tp, "--blocking")
    assert tp("ask", "T-0001", "And then?", *OPTIONS, "--recommend", "a").code == 0
    assert tp("--json", "decide", "T-0001", "1", "b").data["unblocked"] is False
    assert tp("--json", "show", "T-0001").data["status"] == "blocked"
    assert tp("--json", "decide", "T-0001", "2", "a").data["unblocked"] is True


def test_tp_answer_on_a_decision_is_a_custom_answer(tp: Runner) -> None:
    _decision(tp, "--blocking")
    result = tp("--json", "answer", "T-0001", "1", "neither: drop the colours")
    assert result.data["unblocked"] is True
    question = _question(tp)
    assert question["resolution"]["via"] == "custom"
    assert "choice" not in question["resolution"]
    assert question["answer"] == "neither: drop the colours"


def test_done_refuses_while_a_decision_handed_to_the_agent_is_unsettled(tp: Runner) -> None:
    _decision(tp)
    assert tp("decide", "T-0001", "1", "--agent").code == 0
    assert tp("start", "T-0001").code == 0
    refused = tp("--json", "done", "T-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_OPEN_DECISION"
    assert tp("decide", "T-0001", "1", "b", "--note", "simpler").code == 0
    assert tp("done", "T-0001").code == 0


@pytest.mark.parametrize(
    "args",
    [
        ("1",),
        ("1", "a", "--recommended"),
        ("1", "--recommended", "--agent"),
        ("1", "z"),
    ],
)
def test_a_bad_settle_is_a_usage_error(tp: Runner, args: tuple[str, ...]) -> None:
    _decision(tp)
    result = tp("--json", "decide", "T-0001", *args)
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_as_recommended_needs_a_recommendation(tp: Runner) -> None:
    _decision(tp, "--blocking")
    assert tp("--json", "decide", "T-0001", "1", "--recommended").error["code"] == "E_USAGE"


def test_decide_needs_a_decision(tp: Runner) -> None:
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    assert tp("ask", "T-0001", "Which rounding?").code == 0
    assert tp("--json", "decide", "T-0001", "1", "a").error["code"] == "E_USAGE"
    assert tp("--json", "decide", "T-0001", "2", "a").error["code"] == "E_NOT_FOUND"


def test_a_settled_decision_cannot_be_handed_over(tp: Runner) -> None:
    _decision(tp)
    assert tp("decide", "T-0001", "1", "a").code == 0
    assert tp("--json", "decide", "T-0001", "1", "--agent").error["code"] == "E_USAGE"
