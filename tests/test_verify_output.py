"""`verify_output`: keeping a verify run's output tail out of the committed store.

Every test fails a verify command that prints `MARKER`, standing in for output that must not
enter git, and then looks for it in `tasks.jsonl`, in the new lines of `events.jsonl`, and in the
local file. The command builds the marker from two halves, so the command itself, which is stored,
never contains it.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import Runner

MARKER = "leaked-value"
LEAK_CMD = "print('leaked' + '-value'); raise SystemExit(3)"


def _plan(root: Path, name: str) -> str:
    return (root / ".plan" / name).read_text(encoding="utf-8")


def _record(root: Path, task_id: str) -> dict[str, object]:
    for line in _plan(root, "tasks.jsonl").splitlines():
        record = json.loads(line)
        if record["id"] == task_id:
            return record
    msg = f"{task_id} not in the store"
    raise AssertionError(msg)


def _fail_done(tp: Runner) -> dict[str, Any]:
    """Add a task whose verify prints the secret and fails, run `tp task done`, return the error."""
    tp("add", "Calc", "--verify", LEAK_CMD)
    tp("start", "T-0001")
    result = tp("--json", "done", "T-0001")
    assert result.code == 2
    return result.error


def test_store_mode_keeps_the_tail_as_before(tp: Runner, store_root: Path) -> None:
    _fail_done(tp)
    last = _record(store_root, "T-0001")["last_verify"]
    assert isinstance(last, dict)
    assert MARKER in last["output_tail"]
    assert set(last) == {"ts", "exit_code", "duration_s", "output_tail", "timed_out"}


def test_local_mode_writes_the_tail_to_an_ignored_file(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    events_before = _plan(store_root, "events.jsonl")
    error = _fail_done(tp)
    assert MARKER in error["details"]["output_tail"]
    last = _record(store_root, "T-0001")["last_verify"]
    assert isinstance(last, dict)
    assert last["output_tail"] == ""
    assert last["output_file"] == ".plan/.verify/T-0001.txt"
    assert last["exit_code"] == 3
    new_events = _plan(store_root, "events.jsonl").removeprefix(events_before)
    assert new_events
    assert MARKER not in new_events
    local = (store_root / ".plan" / ".verify" / "T-0001.txt").read_text(encoding="utf-8")
    assert MARKER in local
    assert ".verify/" in _plan(store_root, ".gitignore").splitlines()


def test_none_mode_keeps_no_tail_anywhere(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "none")
    error = _fail_done(tp)
    assert MARKER in error["details"]["output_tail"]
    last = _record(store_root, "T-0001")["last_verify"]
    assert isinstance(last, dict)
    assert last["output_tail"] == ""
    assert last["output_dropped"] is True
    assert "output_file" not in last
    assert MARKER not in _plan(store_root, "tasks.jsonl")
    assert MARKER not in _plan(store_root, "events.jsonl")
    assert not (store_root / ".plan" / ".verify").exists()


def test_tp_verify_follows_the_mode_too(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    tp("add", "Calc", "--verify", LEAK_CMD)
    assert tp("--json", "verify", "T-0001").code == 2
    assert MARKER not in _plan(store_root, "tasks.jsonl")
    assert MARKER not in _plan(store_root, "events.jsonl")


def test_switching_to_local_does_not_log_the_old_tail_again(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_done(tp)
    events_before = _plan(store_root, "events.jsonl")
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    assert tp("--json", "done", "T-0001").code == 2
    new_events = _plan(store_root, "events.jsonl").removeprefix(events_before)
    assert new_events
    assert MARKER not in new_events
    assert "[redacted: " in new_events


@pytest.mark.parametrize("mode", ["store", "local", "none"])
def test_init_ignores_the_verify_directory(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setenv("TP_VERIFY_OUTPUT", mode)
    tp("init")
    gitignore = tmp_path / ".plan" / ".gitignore"
    assert ".verify/" in gitignore.read_text(encoding="utf-8").splitlines()
    gitignore.write_text(".lock\n.hookstate\nloop.log\n*.tmp\n", encoding="utf-8")
    result = tp("--json", "init")
    assert result.data["updated"] == [".plan/.gitignore"]
    assert gitignore.read_text(encoding="utf-8").endswith("*.tmp\n.verify/\n")
    assert tp("--json", "init").data["updated"] == []


def test_scrub_output_blanks_stored_tails_one_event_each(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_done(tp)
    tp("add", "Other", "--verify", LEAK_CMD)
    tp("verify", "T-0002")
    tp("add", "Untouched")
    events_before = _plan(store_root, "events.jsonl")
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    result = tp("--json", "scrub-output")
    assert result.code == 0
    assert result.data["scrubbed"] == ["T-0001", "T-0002"]
    assert MARKER not in _plan(store_root, "tasks.jsonl")
    new_events = _plan(store_root, "events.jsonl").removeprefix(events_before).splitlines()
    assert [json.loads(line)["action"] for line in new_events] == ["scrub-output"] * 2
    assert MARKER not in "".join(new_events)
    for task_id in ("T-0001", "T-0002"):
        local = store_root / ".plan" / ".verify" / f"{task_id}.txt"
        assert MARKER in local.read_text(encoding="utf-8")
    assert tp("--json", "scrub-output").data["scrubbed"] == []


def test_scrub_output_in_store_mode_warns(tp: Runner, store_root: Path) -> None:
    _fail_done(tp)
    result = tp("--json", "scrub-output")
    assert result.data["scrubbed"] == ["T-0001"]
    assert "verify_output" in result.data["note"]
    assert not (store_root / ".plan" / ".verify").exists()


def test_scrub_output_needs_a_store(tp: Runner, tmp_path: Path) -> None:
    del tmp_path
    result = tp("--json", "scrub-output")
    assert result.code == 4
    assert result.error["code"] == "E_NO_STORE"


def test_export_says_where_the_output_is(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "local")
    _fail_done(tp)
    exported = tp("export", "task", "T-0001", "--no-timestamp").out
    assert "Output: `.plan/.verify/T-0001.txt`, kept out of git." in exported
    assert MARKER not in exported
    monkeypatch.setenv("TP_VERIFY_OUTPUT", "none")
    tp("done", "T-0001")
    assert "Output: not kept" in tp("export", "task", "T-0001", "--no-timestamp").out
