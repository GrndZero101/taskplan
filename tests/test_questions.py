"""Questions recorded instead of asked, and tasks blocked until the owner decides.

Blocking on a decision is the one rule in this round held in data, so these tests also check it
registers the `needs-decision` store feature, and removes it again, touching nothing else in
`config.toml`.
"""

import json
from pathlib import Path

from typer.testing import CliRunner

from taskplan.cli import app
from tests.helpers import OK_CMD, Runner

CONFIG_WITH_COMMENTS = (
    '# project settings, kept by hand\nprefix = "T"\nverify_timeout = 600  # seconds\n\n# the end\n'
)


def _config(root: Path) -> Path:
    """Return the store's config file."""
    return root / ".plan" / "config.toml"


def _doing(tp: Runner) -> None:
    """Add T-0001 and start it."""
    assert tp("add", "Rounding", "--verify", OK_CMD).code == 0
    assert tp("start", "T-0001").code == 0


def test_ask_records_a_numbered_question_and_leaves_the_status(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    _doing(tp)
    asked = tp("--json", "--full", "ask", "T-0001", "Which rounding?")
    assert asked.code == 0
    assert (asked.data["n"], asked.data["text"], asked.data["answer"]) == (
        1,
        "Which rounding?",
        None,
    )
    task = tp("--json", "show", "T-0001").data
    assert task["status"] == "doing"
    assert task["questions"][0]["actor"] == "agent"
    assert tp("--json", "ask", "T-0001", "And the currency?").data["n"] == 2


def test_blocking_on_a_decision_needs_an_open_question(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    refused = tp("--json", "block", "T-0001", "--needs-decision", "--reason", "x")
    assert refused.code == 1
    assert "tp question ask" in refused.error["details"]["hint"]
    tp("ask", "T-0001", "Which rounding?")
    blocked = tp("--json", "--full", "block", "T-0001", "--needs-decision", "--reason", "x")
    assert blocked.data["needs_decision"] is True
    status = tp("--json", "status").data
    assert status["needs_decision"] == ["T-0001"]
    assert status["open_questions"] == 1


def test_the_feature_is_registered_and_removed_leaving_other_lines(
    tp: Runner, store_root: Path
) -> None:
    config = _config(store_root)
    config.write_text(CONFIG_WITH_COMMENTS, encoding="utf-8", newline="\n")
    _doing(tp)
    tp("ask", "T-0001", "Which rounding?")
    # Every task records when it entered its status, so status-since stays registered throughout.
    alone = CONFIG_WITH_COMMENTS + 'features = ["status-since"]\n'
    assert config.read_bytes() == alone.encode()
    tp("block", "T-0001", "--needs-decision", "--reason", "x")
    expected = CONFIG_WITH_COMMENTS + 'features = ["needs-decision", "status-since"]\n'
    assert config.read_bytes() == expected.encode()
    tp("answer", "T-0001", "1", "half up")
    tp("unblock", "T-0001")
    assert config.read_bytes() == alone.encode()


def test_unblock_waits_for_every_answer(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    tp("ask", "T-0001", "Which rounding?")
    tp("block", "T-0001", "--needs-decision", "--reason", "rounding")
    refused = tp("--json", "unblock", "T-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_OPEN_QUESTIONS"
    assert refused.error["details"]["questions"] == [{"n": 1, "text": "Which rounding?"}]
    answered = tp("--json", "--full", "answer", "T-0001", "1", "half up")
    assert answered.data["answer"] == "half up"
    unblocked = tp("--json", "--full", "unblock", "T-0001")
    assert unblocked.code == 0
    assert "needs_decision" not in unblocked.data
    assert tp("--json", "status").data["needs_decision"] == []


def test_questions_lists_across_the_store(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    tp("add", "Other", "--verify", OK_CMD)
    tp("ask", "T-0001", "First?")
    tp("ask", "T-0002", "Second?")
    tp("answer", "T-0001", "1", "yes")
    every = tp("--json", "questions").data
    assert [(row["task"], row["n"]) for row in every] == [("T-0001", 1), ("T-0002", 1)]
    still_open = tp("--json", "questions", "--open").data
    assert [(row["task"], row["text"]) for row in still_open] == [("T-0002", "Second?")]


def test_answering_a_missing_question_is_not_found(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    result = tp("--json", "answer", "T-0001", "3", "x")
    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"


def test_next_names_a_task_waiting_on_a_decision(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    tp("ask", "T-0001", "Which rounding?")
    tp("block", "T-0001", "--needs-decision", "--reason", "rounding")
    result = tp("--json", "next")
    assert result.code == 3
    assert result.error["details"]["needs_decision"] == ["T-0001"]
    assert "answer" in result.error["details"]["hint"]


def test_the_hooks_name_a_task_waiting_on_a_decision(tp: Runner, store_root: Path) -> None:
    _doing(tp)
    tp("ask", "T-0001", "Which rounding?")
    tp("block", "T-0001", "--needs-decision", "--reason", "rounding")
    brief = tp("hook", "session-start").out
    assert "### Needs a decision\n- T-0001 Rounding" in brief
    result = CliRunner().invoke(app, ["--root", str(store_root), "hook", "stop"], input="{}")
    assert result.exit_code == 0
    assert "needs a decision: T-0001" in json.loads(result.stdout)["systemMessage"]


def test_cancelling_clears_the_decision(tp: Runner, store_root: Path) -> None:
    _doing(tp)
    tp("ask", "T-0001", "Which rounding?")
    tp("block", "T-0001", "--needs-decision", "--reason", "rounding")
    cancelled = tp("--json", "--full", "cancel", "T-0001", "--reason", "dropped")
    assert "needs_decision" not in cancelled.data
    assert 'features = ["status-since"]' in _config(store_root).read_text(encoding="utf-8")
