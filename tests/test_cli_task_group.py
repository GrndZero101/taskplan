"""`tp task` groups the 19 task verbs, the loop included; the old top-level names are aliases."""

import json
from pathlib import Path

import pytest
from typer.main import get_group

from taskplan.aliases import Move, moves
from taskplan.cli import app
from tests.helpers import OK_CMD, Runner

VERBS = (
    "next",
    "start",
    "brief",
    "verify",
    "note",
    "trailer",
    "done",
    "block",
    "unblock",
    "add",
    "edit",
    "show",
    "list",
    "changes",
    "open",
    "cancel",
    "reopen",
    "attest",
    "approve",
)

# One invocation per verb whose answer does not depend on when or how often it runs: a missing
# task, an empty store, or a refusal. Run under both names, each must print the same stdout.
SAME_UNDER_BOTH = {
    "next": ("next",),
    "start": ("start", "T-0999"),
    "brief": ("brief", "T-0999"),
    "verify": ("verify", "T-0999"),
    "note": ("note", "T-0999", "a note"),
    "trailer": ("trailer", "T-0999"),
    "done": ("done", "T-0999"),
    "block": ("block", "T-0999", "--reason", "waits"),
    "unblock": ("unblock", "T-0999"),
    "add": ("add", "Fix", "--allow-path", "x/**"),
    "edit": ("edit", "T-0999", "--priority", "1"),
    "show": ("show", "T-0999"),
    "list": ("list",),
    "changes": ("changes", "T-0999"),
    "open": ("open", "T-0999"),
    "cancel": ("cancel", "T-0999", "--reason", "not needed"),
    "reopen": ("reopen", "T-0999", "--reason", "again"),
    "attest": ("attest", "T-0999", "--role", "review", "--result", "pass"),
    "approve": ("approve", "C-0999"),
}


def test_the_19_old_names_are_aliases_of_the_task_group() -> None:
    found = moves(get_group(app))
    for verb in VERBS:
        assert Move(verb, f"task {verb}") in found


def test_every_verb_has_a_parity_case() -> None:
    assert set(SAME_UNDER_BOTH) == set(VERBS)


@pytest.mark.parametrize("verb", VERBS)
def test_a_verb_gives_the_same_stdout_and_exit_code_under_both_names(
    verb: str, tp: Runner, store_root: Path
) -> None:
    del store_root
    args = SAME_UNDER_BOTH[verb]
    old = tp("--json", *args)
    new = tp("--json", "task", *args)
    assert old.out == new.out
    assert old.code == new.code
    assert f"tp {verb} is now tp task {verb}" in old.err
    assert "is now" not in new.err


def _assert_refused_under_both(tp: Runner, *args: str) -> None:
    """Run `args` under the old and the new name: both refuse alike, for want of a terminal."""
    old = tp("--json", *args)
    new = tp("--json", "task", *args)
    assert old.code == new.code == 1
    assert old.out == new.out
    assert json.loads(new.out)["error"]["code"] == "E_USAGE"


def test_approve_without_a_terminal_is_refused_under_both_names(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Review the release", "--kind", "checkpoint", "--verify", OK_CMD)
    _assert_refused_under_both(tp, "approve", "C-0001")
    assert tp("--json", "show", "C-0001").data["status"] == "todo"


def test_allow_path_from_an_agent_is_refused_under_both_names(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Fix the parser", "--verify", OK_CMD)
    _assert_refused_under_both(tp, "edit", "T-0001", "--allow-path", "x/**")
    _assert_refused_under_both(tp, "add", "Other", "--allow-path", "x/**")
    assert "allow_paths" not in tp("--json", "--full", "show", "T-0001").data
    assert tp("--json", "list").data == tp("--json", "task", "list").data


def test_reset_rounds_from_an_agent_is_refused_under_both_names(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Fix the parser", "--verify", OK_CMD)
    tp("block", "T-0001", "--reason", "waits on the API")
    _assert_refused_under_both(tp, "unblock", "T-0001", "--reset-rounds")
    assert tp("--json", "show", "T-0001").data["status"] == "blocked"


def test_the_loop_runs_under_the_new_forms(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("task", "add", "Fix the parser", "--verify", OK_CMD).code == 0
    started = tp("--json", "task", "next", "--start")
    assert started.code == 0
    assert started.data["id"] == "T-0001"
    assert tp("task", "note", "T-0001", "tried the lexer first").code == 0
    assert tp("task", "verify", "T-0001").code == 0
    assert "T-0001" in tp("--no-json", "task", "trailer", "T-0001").out
    assert tp("task", "done", "T-0001").code == 0
    assert tp("--json", "task", "show", "T-0001").data["status"] == "done"
    assert tp("--json", "task", "next").code == 3


def test_a_bare_tp_task_prints_the_group_help(tp: Runner) -> None:
    result = tp("task")
    assert result.code == 0
    for verb in VERBS:
        assert verb in result.err
