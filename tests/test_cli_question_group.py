"""`tp question` groups ask, answer, decide, list and decisions; the old names are aliases."""

from pathlib import Path

from typer.main import get_group

from taskplan.aliases import Move, moves
from taskplan.cli import app
from tests.helpers import OK_CMD, Runner

QUESTION_MOVES = [
    Move("ask", "question ask"),
    Move("answer", "question answer"),
    Move("decide", "question decide"),
    Move("questions", "question list"),
    Move("decisions", "question decisions"),
]
OPTIONS = ("--option", "Half up", "--option", "Banker's", "--recommend", "a")


def test_the_five_old_names_are_aliases_of_the_question_group() -> None:
    found = moves(get_group(app))
    for move in QUESTION_MOVES:
        assert move in found


def test_a_question_is_asked_listed_and_answered_under_the_new_forms(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Round the totals", "--verify", OK_CMD)
    assert tp("question", "ask", "T-0001", "Which rounding?").code == 0
    listed = tp("--json", "question", "list").data
    assert [(row["task"], row["n"], row["text"]) for row in listed] == [
        ("T-0001", 1, "Which rounding?")
    ]
    assert tp("question", "answer", "T-0001", "1", "half up").code == 0
    assert tp("--json", "question", "list").data[0]["answer"] == "half up"


def test_a_decision_is_listed_and_settled_under_the_new_forms(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Round the totals", "--verify", OK_CMD)
    assert tp("question", "ask", "T-0001", "Which rounding?", *OPTIONS).code == 0
    assert [row["id"] for row in tp("--json", "question", "decisions").data] == ["T-0001"]
    assert tp("question", "decide", "T-0001", "1", "--recommended").code == 0
    assert tp("--json", "question", "decisions").data == []


def test_an_old_name_prints_what_its_new_form_prints_and_names_it(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Round the totals", "--verify", OK_CMD)
    tp("question", "ask", "T-0001", "Which rounding?")
    new = tp("--json", "question", "list")
    old = tp("--json", "questions")
    assert old.out == new.out
    assert old.code == new.code == 0
    assert "tp questions is now tp question list" in old.err
    assert new.err == ""


def test_a_bare_tp_question_prints_the_group_help(tp: Runner) -> None:
    result = tp("question")
    assert result.code == 0
    # A bare group prints its help where typer prints help it was not asked for: stderr.
    for name in ("ask", "answer", "decide", "list", "decisions"):
        assert name in result.err
