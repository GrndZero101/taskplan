"""Runs: events carry the open run's id, and `tp run show` / `tp store export run` report on it."""

import json
from pathlib import Path

import pytest

from tests.gitrepo import git, hide_git_config, init_repo, needs_git, write
from tests.helpers import BAD_CMD, OK_CMD, Runner


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config."""
    hide_git_config(monkeypatch, tmp_path)


def _events(root: Path) -> list[dict[str, object]]:
    """Return every event in the store's log."""
    lines = (root / ".plan" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_events_carry_the_open_run_and_only_while_it_is_open(tp: Runner, store_root: Path) -> None:
    tp("add", "Before", "--verify", OK_CMD)
    started = tp("--json", "run", "start", "--label", "night shift")
    assert started.data["id"] == "R-0001"
    tp("add", "During", "--verify", OK_CMD)
    ended = tp("--json", "run", "end", "--reason", "phase closed")
    assert ended.data["end_reason"] == "phase closed"
    tp("add", "After", "--verify", OK_CMD)
    runs = {event["target"]: event.get("run") for event in _events(store_root)}
    assert runs == {"T-0001": None, "R-0001": "R-0001", "T-0002": "R-0001", "T-0003": None}


def test_one_run_at_a_time(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("run", "start")
    second = tp("--json", "run", "start")
    assert second.code == 1
    assert second.error["code"] == "E_RUN_OPEN"
    tp("run", "end")
    assert tp("--json", "run", "end").error["code"] == "E_USAGE"
    assert tp("--json", "run", "start").data["id"] == "R-0002"
    assert [run["id"] for run in tp("--json", "run", "list").data] == ["R-0001", "R-0002"]


def test_a_store_without_runs_has_no_runs_file(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    assert not (store_root / ".plan" / "runs.jsonl").exists()
    assert all("run" not in event for event in _events(store_root))


def test_an_unknown_run_is_not_found(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("--json", "run", "show", "R-0009").code == 4


@needs_git
def test_run_show_lists_what_closed_and_what_waits(tp: Runner, tmp_path: Path) -> None:
    init_repo(tmp_path, ignore="no-gitconfig\n.plan/\n")
    tp("init")
    tp("add", "Ship it", "--verify", OK_CMD)
    tp("add", "Stuck", "--verify", OK_CMD)
    tp("run", "start", "--label", "phase 1")
    tp("start", "T-0001")
    write(tmp_path, "src/a.py")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "feat: ship", "-m", "Task: T-0001")
    tp("done", "T-0001")
    tp("block", "T-0002", "--reason", "no credentials")
    tp("run", "end", "--reason", "blocked")
    report = tp("--json", "run", "show", "R-0001").data
    head = git(tmp_path, "rev-parse", "HEAD")
    assert report["closed"] == [
        {"id": "T-0001", "title": "Ship it", "kind": "task", "merged_in": [head]}
    ]
    assert report["started"] == ["T-0001"]
    assert report["waiting"]["blocked"] == [
        {"id": "T-0002", "title": "Stuck", "reason": "no credentials"}
    ]


def test_the_report_gathers_rounds_signoffs_questions_and_checkpoints(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write("max_rounds = 5\n")
    monkeypatch.setenv("TP_ACTOR", "builder")
    tp("add", "Flaky", "--verify", BAD_CMD)
    tp("add", "Skipped", "--verify", BAD_CMD)
    tp("run", "start")
    tp("start", "T-0001")
    tp("done", "T-0001")
    tp("done", "T-0001")
    tp("ask", "T-0001", "Which rounding?")
    tp("block", "T-0001", "--needs-decision", "--reason", "rounding")
    tp("start", "T-0002")
    monkeypatch.setenv("TP_ACTOR", "reviewer")
    tp("attest", "T-0002", "--role", "review", "--result", "fail")
    tp("done", "T-0002", "--skip-verify", "--reason", "cannot run here")
    tp("add", "Review", "--kind", "checkpoint", "--dep", "T-0002")
    report = tp("--json", "run", "show", "R-0001").data
    assert report["rounds"] == [{"id": "T-0001", "rounds": 2}]
    assert report["signoffs"] == [
        {"task": "T-0002", "role": "review", "result": "fail", "actor": "reviewer"}
    ]
    assert report["questions"][0]["text"] == "Which rounding?"
    assert report["questions"][0]["answer"] is None
    assert report["needs_decision"] == ["T-0001"]
    assert report["skipped_verifies"] == ["T-0002"]
    assert report["checkpoints_added"] == ["C-0001"]
    assert report["waiting"]["awaiting_approval"] == ["C-0001"]
    assert report["waiting"]["needs_decision"] == ["T-0001"]


def test_export_run_is_stable(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    tp("run", "start", "--label", "phase 1")
    tp("start", "T-0001")
    tp("done", "T-0001")
    tp("run", "end", "--reason", "done")
    first = tp("--no-json", "export", "run", "R-0001")
    assert first.code == 0
    assert first.out.startswith("# Run R-0001 — phase 1\n")
    assert "- [x] T-0001 One" in first.out
    assert first.out.rstrip().endswith("Nothing.")
    assert tp("--no-json", "export", "run", "R-0001").out == first.out
    page = store_root / "review.md"
    assert tp("--json", "export", "run", "R-0001", "-o", str(page)).code == 0
    assert page.read_text(encoding="utf-8") == first.out
