"""T-0103: one `tp question decide` call settles several decisions, all or none."""

from typing import Any

import pytest

from taskplan.decide_many import parse_decide_args
from taskplan.errors import TpError
from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

TWO = ("--option", "Stuck first: built", "--option", "Yours first: re-order")
THREE = (*TWO, "--option", "Neither: wait")


def _task(tp: Runner, title: str) -> str:
    result = tp("--json", "task", "add", title, "--verify", OK_CMD)
    assert result.code == 0, result.err
    return result.data["id"]


def _ask(tp: Runner, task_id: str, options: tuple[str, ...] = TWO) -> None:
    result = tp("question", "ask", task_id, "Which first?", *options, "--recommend", "a")
    assert result.code == 0, result.err


def _questions(tp: Runner, task_id: str) -> list[dict[str, Any]]:
    return tp("--json", "task", "show", task_id).data["questions"]


def _answers(tp: Runner, task_id: str) -> list[str | None]:
    return [question.get("answer") for question in _questions(tp, task_id)]


def test_several_targets_settle_on_their_recommendations(tp: Runner) -> None:
    one, two = _task(tp, "One"), _task(tp, "Two")
    _ask(tp, one)
    _ask(tp, two)
    result = tp("--json", "question", "decide", f"{one}:1", f"{two}:1", "--recommended")
    assert result.code == 0, result.err
    settled = result.data["settled"]
    assert [(entry["id"], entry["n"]) for entry in settled] == [(one, 1), (two, 1)]
    assert _answers(tp, one) == ["a: Stuck first"]
    assert _answers(tp, two) == ["a: Stuck first"]


def test_all_settles_every_decision_still_waiting_on_the_task(tp: Runner) -> None:
    one = _task(tp, "One")
    for _ in range(3):
        _ask(tp, one)
    assert tp("question", "decide", one, "1", "b").code == 0
    assert tp("question", "decide", one, "3", "--agent").code == 0
    result = tp("--json", "question", "decide", f"{one}:all", "--recommended")
    assert result.code == 0, result.err
    assert [entry["n"] for entry in result.data["settled"]] == [2]
    assert _answers(tp, one) == ["b: Yours first", "a: Stuck first", None]


def test_all_is_case_blind_and_never_a_glob(tp: Runner) -> None:
    one = _task(tp, "One")
    _ask(tp, one)
    assert tp("question", "decide", f"{one}:ALL", "--recommended").code == 0
    refused = tp("--json", "question", "decide", f"{one}:*", "--recommended")
    assert refused.code == 1
    assert "all" in refused.error["message"]


def test_a_shared_key_applies_to_every_target(tp: Runner) -> None:
    one, two = _task(tp, "One"), _task(tp, "Two")
    _ask(tp, one)
    _ask(tp, two)
    result = tp("question", "decide", f"{one}:1", f"{two}:1", "b")
    assert result.code == 0, result.err
    assert _answers(tp, one) == ["b: Yours first"]
    assert _answers(tp, two) == ["b: Yours first"]


def test_a_key_one_target_lacks_settles_nothing_and_names_it(tp: Runner) -> None:
    one, two = _task(tp, "One"), _task(tp, "Two")
    _ask(tp, one, THREE)
    _ask(tp, two)
    refused = tp("--json", "question", "decide", f"{one}:1", f"{two}:1", "c")
    assert refused.code == 1
    assert refused.error["message"].startswith(f"{two}:1: ")
    assert "nothing was settled" in refused.error["message"]
    assert refused.error["details"]["target"] == f"{two}:1"
    assert _answers(tp, one) == [None]


def test_a_malformed_target_settles_nothing_and_says_the_form(tp: Runner) -> None:
    one = _task(tp, "One")
    _ask(tp, one)
    refused = tp("--json", "question", "decide", f"{one}:1", "T-0009", "--recommended")
    assert refused.code == 1
    assert "'T-0009'" in refused.error["message"]
    assert "ID:N or ID:all" in refused.error["details"]["hint"]
    assert _answers(tp, one) == [None]


def test_a_target_with_nothing_waiting_settles_nothing(tp: Runner) -> None:
    one, two = _task(tp, "One"), _task(tp, "Two")
    _ask(tp, one)
    refused = tp("--json", "question", "decide", f"{one}:1", f"{two}:all", "--recommended")
    assert refused.code == 1
    assert f"{two}:all" in refused.error["message"]
    assert "no decision waiting" in refused.error["message"]
    assert _answers(tp, one) == [None]


def test_an_unknown_task_settles_nothing_and_names_the_target(tp: Runner) -> None:
    one = _task(tp, "One")
    _ask(tp, one)
    refused = tp("--json", "question", "decide", f"{one}:1", "T-0099:1", "--recommended")
    assert refused.code == 4
    assert refused.error["details"]["target"] == "T-0099:1"
    assert _answers(tp, one) == [None]


def test_targets_in_two_projects_are_refused(tp: Runner) -> None:
    refused = tp("--json", "question", "decide", "api:T-0001:1", "web:T-0001:1", "a")
    assert refused.code == 1
    assert "decide one project at a time" in refused.error["message"]


def test_the_one_target_form_prints_as_it_always_has(tp: Runner) -> None:
    one = _task(tp, "One")
    _ask(tp, one)
    result = tp("--json", "question", "decide", one, "1", "b")
    assert result.code == 0, result.err
    assert "settled" not in result.data
    assert result.data["id"] == one
    _ask(tp, one)
    plain = tp("--no-json", "question", "decide", one, "2", "--recommended")
    assert plain.out.strip() == f"{one} decision 2 settled: a: Stuck first"


def test_parse_reads_both_forms() -> None:
    single = parse_decide_args(["T-1", "2", "b"])
    assert single.single
    assert (single.targets[0].task_id, single.targets[0].number, single.choice) == ("T-1", 2, "b")
    several = parse_decide_args(["api:M-0014:1", "T-0082:all", "a"])
    assert not several.single
    assert [(t.task_id, t.number) for t in several.targets] == [("api:M-0014", 1), ("T-0082", None)]
    assert several.choice == "a"
    assert parse_decide_args(["T-0001:2"]).choice is None


@pytest.mark.parametrize("bad", [["T-0001:0"], ["T-0001:x"], [":1"], ["a"]])
def test_parse_refuses_a_bad_target(bad: list[str]) -> None:
    with pytest.raises(TpError) as caught:
        parse_decide_args(bad)
    assert caught.value.code.value == "E_USAGE"
