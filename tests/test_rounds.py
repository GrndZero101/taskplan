"""Fix rounds: `tp task done` counts each refusal on the task's merits, and blocks at `max_rounds`."""

from pathlib import Path

import pytest

from tests.helpers import BAD_CMD, Runner

# Passes once a file named `ok` exists in the repo root.
FLIP_CMD = "import pathlib, sys; sys.exit(0 if pathlib.Path('ok').exists() else 1)"


def _configure(root: Path, text: str) -> None:
    """Append `text` to the store's config file."""
    with (root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(text)


def _doing(tp: Runner, verify: str = BAD_CMD) -> None:
    """Add T-0001 with `verify` and start it."""
    assert tp("add", "Step", "--verify", verify).code == 0
    assert tp("start", "T-0001").code == 0


def test_the_last_round_blocks_the_task(tp: Runner, store_root: Path) -> None:
    _configure(store_root, "max_rounds = 2\n")
    _doing(tp)
    first = tp("--json", "done", "T-0001")
    assert first.code == 2
    assert "blocked" not in first.error["details"]
    second = tp("--json", "done", "T-0001")
    assert second.code == 2
    assert second.error["details"]["blocked"] is True
    task = tp("--json", "show", "T-0001").data
    assert task["status"] == "blocked"
    assert task["rounds"] == 2
    assert task["blocked_reason"] == "failed 2 rounds"


def test_tp_verify_counts_no_round(tp: Runner, store_root: Path) -> None:
    _configure(store_root, "max_rounds = 2\n")
    _doing(tp)
    for _ in range(5):
        assert tp("--json", "verify", "T-0001").code == 2
    task = tp("--json", "show", "T-0001").data
    assert "rounds" not in task
    assert task["status"] == "doing"


def test_unblock_keeps_the_count_and_reset_needs_a_terminal(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(store_root, "max_rounds = 2\n")
    _doing(tp)
    tp("done", "T-0001")
    tp("done", "T-0001")
    refused = tp("--json", "unblock", "T-0001", "--reset-rounds")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"
    unblocked = tp("--json", "--full", "unblock", "T-0001")
    assert unblocked.data["status"] == "todo"
    assert unblocked.data["rounds"] == 2
    tp("start", "T-0001")
    again = tp("--json", "done", "T-0001")
    assert again.error["details"]["blocked"] is True
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    reset = tp("--json", "--full", "unblock", "T-0001", "--reset-rounds")
    assert "rounds" not in reset.data


def test_no_limit_never_blocks(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    for _ in range(3):
        assert tp("--json", "done", "T-0001").code == 2
    task = tp("--json", "show", "T-0001").data
    assert task["status"] == "doing"
    assert task["rounds"] == 3


def test_reopen_resets_the_count(tp: Runner, store_root: Path) -> None:
    _doing(tp, FLIP_CMD)
    tp("done", "T-0001")
    (store_root / "ok").write_text("", encoding="utf-8")
    assert tp("--json", "--full", "done", "T-0001").data["rounds"] == 1
    reopened = tp("--json", "--full", "reopen", "T-0001", "--reason", "regression")
    assert "rounds" not in reopened.data


def test_a_failed_signoff_counts_a_round_and_a_missing_one_does_not(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(
        store_root, 'max_rounds = 1\n\n[[signoff_rules]]\ntag = "calc"\nroles = ["review"]\n'
    )
    monkeypatch.setenv("TP_ACTOR", "builder")
    tp("add", "Core", "--tag", "calc", "--verify", FLIP_CMD)
    tp("start", "T-0001")
    missing = tp("--json", "done", "T-0001")
    assert missing.error["code"] == "E_SIGNOFF_MISSING"
    assert "rounds" not in tp("--json", "show", "T-0001").data
    monkeypatch.setenv("TP_ACTOR", "reviewer")
    tp("attest", "T-0001", "--role", "review", "--result", "fail")
    failed = tp("--json", "done", "T-0001")
    assert failed.code == 1
    assert failed.error["details"]["blocked"] is True
    task = tp("--json", "show", "T-0001").data
    assert (task["status"], task["rounds"]) == ("blocked", 1)


def test_show_and_export_give_the_count(tp: Runner, store_root: Path) -> None:
    del store_root
    _doing(tp)
    tp("done", "T-0001")
    exported = tp("--no-json", "export", "task", "T-0001", "--no-timestamp")
    assert "| Rounds | 1 |" in exported.out
    shown = tp("--no-json", "show", "T-0001")
    assert "Rounds" in shown.out
