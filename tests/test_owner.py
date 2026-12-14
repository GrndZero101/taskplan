"""The `owner` field: a task the owner must do, never handed to the agent."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.hooks import HookState, session_brief, stop_decision
from taskplan.models import Kind, Owner, Status, Task
from taskplan.transitions import effective_owner, is_ready
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
CHECKPOINT_REFUSAL = "a checkpoint is always the owner's; --owner is for other kinds"


@pytest.fixture(autouse=True)
def _json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report every command as JSON."""
    monkeypatch.setenv("TP_JSON", "1")


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _config(store_root: Path) -> str:
    """Return the store's config.toml."""
    return (store_root / ".plan" / "config.toml").read_text(encoding="utf-8")


def test_agent_owner_is_not_stored() -> None:
    assert "owner" not in _task("T-0001", owner="agent").model_dump(mode="json")
    human = _task("T-0001", owner="human")
    dumped = human.model_dump(mode="json")
    assert dumped["owner"] == "human"
    assert Task.model_validate(dumped).owner is Owner.human


def test_human_owned_task_is_not_ready() -> None:
    dep = _task("T-0001", status=Status.done)
    task = _task("T-0002", depends_on=["T-0001"], owner="human")
    tasks = {"T-0001": dep, "T-0002": task}
    assert not is_ready(task, tasks)
    assert is_ready(task.updated({"owner": None}), tasks)


def test_effective_owner() -> None:
    assert effective_owner(_task("C-0001", kind=Kind.checkpoint)) is Owner.human
    assert effective_owner(_task("T-0001")) is Owner.agent
    assert effective_owner(_task("T-0001", owner="human")) is Owner.human


def test_add_owner_human_registers_the_feature(tp: Runner, store_root: Path) -> None:
    added = tp("add", "Plug in the NAS", "--owner", "human", "--full")
    assert added.data["owner"] == "human"
    assert 'features = ["owner", "status-since"]' in _config(store_root)
    assert tp("edit", "T-0001", "--owner", "agent").code == 0
    assert "owner" not in tp("show", "T-0001").data
    assert 'features = ["status-since"]' in _config(store_root)


def test_owner_on_checkpoint_is_refused(tp: Runner, store_root: Path) -> None:
    refused = tp("add", "Review", "--kind", "checkpoint", "--owner", "human")
    assert refused.error["code"] == "E_USAGE"
    assert refused.error["message"] == CHECKPOINT_REFUSAL
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    edited = tp("edit", "C-0001", "--owner", "human")
    assert edited.error["message"] == CHECKPOINT_REFUSAL
    bulk = store_root / "bulk.yaml"
    bulk.write_text("- title: Gate\n  kind: checkpoint\n  owner: human\n", encoding="utf-8")
    from_file = tp("add", "--from-file", str(bulk))
    assert from_file.error["message"] == CHECKPOINT_REFUSAL


def test_next_skips_human_owned(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plug in the NAS", "--owner", "human")
    assert tp("next").code == 3


def test_list_owner_human(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plug in the NAS", "--owner", "human")
    tp("add", "Write the parser")
    tp("add", "Review", "--kind", "checkpoint")
    human = [task["id"] for task in tp("list", "--owner", "human").data]
    assert human == ["C-0001", "T-0001"]
    assert [task["id"] for task in tp("list", "--owner", "agent").data] == ["T-0002"]


def test_show_names_a_human_owner(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plug in the NAS", "--owner", "human")
    tp("add", "Write the parser")
    shown = tp("--no-json", "show", "T-0001").out
    assert "Owner" in shown
    assert "human" in shown
    assert "Owner" not in tp("--no-json", "show", "T-0002").out


def test_human_task_without_steps_warns(tp: Runner, store_root: Path) -> None:
    del store_root
    warnings = tp("add", "Plug in the NAS", "--owner", "human").data["warnings"]
    assert [(item["code"], item["target"]) for item in warnings] == [("no-steps", "T-0001")]
    assert "owner's" in warnings[0]["message"]
    assert "warnings" not in tp("add", "Write the parser").data
    tp("start", "T-0001")
    tp("done", "T-0001", "--skip-verify", "--reason", "done by hand")
    assert "warnings" not in tp("check").data


def _stop(tasks: dict[str, Task]) -> tuple[bool, str]:
    """Return whether the Stop hook lets Claude stop on `tasks`, and its message."""
    decision = stop_decision(tasks, stop_hook_active=False, state=HookState(), max_blocks=3)
    return decision.allow, decision.message


def test_stop_allows_when_only_human_work_remains() -> None:
    tasks = {
        "T-0001": _task("T-0001", owner="human"),
        "T-0002": _task("T-0002", owner="human", status=Status.doing),
    }
    allow, message = _stop(tasks)
    assert allow
    assert "yours: T-0001, T-0002" in message


def test_stop_still_blocks_on_agent_work() -> None:
    tasks = {"T-0001": _task("T-0001", owner="human"), "T-0002": _task("T-0002")}
    allow, message = _stop(tasks)
    assert not allow
    assert "next is T-0002" in message


def test_brief_lists_yours() -> None:
    tasks = {
        "M-0001": _task("M-0001", kind=Kind.milestone),
        "T-0001": _task("T-0001", title="Plug in the NAS", owner="human", parent="M-0001"),
        "T-0002": _task("T-0002", title="Label the disks", owner="human", status=Status.doing),
    }
    brief = session_brief(tasks)
    assert "### Yours" in brief
    assert "- T-0001 Plug in the NAS (M-0001)" in brief
    assert "- T-0002 Label the disks (doing)" in brief
    assert "The owner does these; do not start them unless asked." in brief
    assert "### Doing:" not in brief
    assert "### Yours" not in session_brief({"T-0001": _task("T-0001")})


def test_owner_closes_their_task_without_verify(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plug in the NAS", "--owner", "human")
    tp("start", "T-0001")
    done = tp("--full", "done", "T-0001")
    assert done.code == 0, done.out
    assert "verify-skipped" not in done.data["tags"]


def test_brief_survives_a_corrupt_event_log(tp: Runner, store_root: Path) -> None:
    tp("add", "Plug in the NAS", "--owner", "human")
    events = store_root / ".plan" / "events.jsonl"
    events.write_text(events.read_text(encoding="utf-8") + "<<<<<<< HEAD\n", encoding="utf-8")
    assert "### Yours" in tp("hook", "session-start").out
