"""The require_parent rules, the Inbox and the setting."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.creating import NewTask
from taskplan.docs import DocStore
from taskplan.errors import ErrorCode, TpError
from taskplan.gate import GatePolicy, requires_verify
from taskplan.inbox import ensure_inbox
from taskplan.models import Task
from taskplan.parents import (
    ParentMode,
    find_inbox,
    orphans,
    parent_warnings,
    refuse_clearing_parent,
    refuse_new_orphans,
    refuse_unreconciled,
)
from taskplan.store import Store
from tests.helpers import Runner

STAMP = datetime(2026, 1, 1, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    data: dict[str, object] = {
        "id": task_id,
        "title": f"Title {task_id}",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    data.update(fields)
    return Task.model_validate(data)


def _map(*tasks: Task) -> dict[str, Task]:
    return {task.id: task for task in tasks}


def _milestone(task_id: str, **fields: object) -> Task:
    return _task(task_id, kind="milestone", **fields)


def test_orphans_are_open_unparented_non_milestones_in_id_order() -> None:
    tasks = _map(
        _task("T-0010"),
        _task("T-0002", status="doing"),
        _task("T-0003", status="done"),
        _milestone("M-0001"),
        _task("T-0004", parent="M-0001"),
    )
    assert [t.id for t in orphans(tasks)] == ["T-0002", "T-0010"]


def test_the_inbox_is_the_lowest_open_milestone_tagged_inbox() -> None:
    tasks = _map(
        _milestone("M-0005", tags=["inbox"]),
        _milestone("M-0002", tags=["inbox"], status="done"),
        _milestone("M-0003", tags=["inbox"]),
    )
    inbox = find_inbox(tasks)
    assert inbox is not None
    assert inbox.id == "M-0003"
    assert find_inbox({}) is None


def test_off_lets_a_new_orphan_through() -> None:
    assert refuse_new_orphans([NewTask(title="x")], {}, "off") is None


def test_new_refuses_an_orphan_and_lists_open_milestones() -> None:
    tasks = _map(_milestone("M-0001", title="Core"), _milestone("M-0002", status="done"))
    with pytest.raises(TpError) as caught:
        refuse_new_orphans([NewTask(title="x")], tasks, "new")
    err = caught.value
    assert err.code is ErrorCode.E_VALIDATION
    assert err.message.startswith("this project requires a milestone")
    assert err.details["milestones"] == [{"id": "M-0001", "title": "Core"}]
    assert err.hint == "pass --parent M-ID, or --inbox"


def test_an_inbox_item_or_a_milestone_is_never_an_orphan() -> None:
    items = [NewTask(title="x", inbox=True), NewTask(title="m", kind="milestone")]
    assert refuse_new_orphans(items, {}, "all") is None


def test_clearing_a_parent_is_refused_unless_off_or_closed() -> None:
    open_task = _task("T-0001", parent="M-0001")
    done_task = _task("T-0002", parent="M-0001", status="done")
    assert refuse_clearing_parent(open_task, {}, "off") is None
    assert refuse_clearing_parent(done_task, {}, "all") is None
    with pytest.raises(TpError) as caught:
        refuse_clearing_parent(open_task, {}, "new")
    assert caught.value.code is ErrorCode.E_VALIDATION


def test_the_guard_trips_only_in_all() -> None:
    tasks = _map(_task("T-0001"))
    assert refuse_unreconciled(tasks, "new") is None
    with pytest.raises(TpError) as caught:
        refuse_unreconciled(tasks, "all")
    assert caught.value.code is ErrorCode.E_UNRECONCILED
    assert caught.value.exit_code == 1
    assert caught.value.details["orphans"] == ["T-0001"]
    assert "tp plan reconcile" in (caught.value.hint or "")


@pytest.mark.parametrize(
    ("mode", "codes"),
    [("new", ["orphan", "duplicate-inbox"]), ("off", ["duplicate-inbox"])],
)
def test_warnings_name_orphans_and_duplicate_inboxes(mode: ParentMode, codes: list[str]) -> None:
    tasks = _map(
        _task("T-0001"),
        _milestone("M-0001", tags=["inbox"]),
        _milestone("M-0002", tags=["inbox"]),
    )
    assert [p.code for p in parent_warnings(tasks, mode)] == codes


def test_an_inbox_needs_no_verify_to_close() -> None:
    inbox = _milestone("M-0001", tags=["inbox"])
    assert requires_verify(inbox, GatePolicy()) is False


def test_ensure_inbox_creates_once(store_root: Path) -> None:
    store = Store.at(store_root)
    docs = DocStore(store.paths.docs, "D")
    with store.transaction("tester") as tx:
        first = ensure_inbox(tx, "M", docs)
        second = ensure_inbox(tx, "M", docs)
    assert first.id == second.id
    assert first.tags == ["inbox"]
    assert first.title == "Inbox"


def _set_mode(config: Path, base: str, mode: str) -> None:
    """Rewrite the config as `base` plus exactly one `require_parent` line."""
    config.write_text(f'{base}require_parent = "{mode}"\n', encoding="utf-8")


def test_the_setting_accepts_three_modes_and_is_a_feature(tp: Runner, store_root: Path) -> None:
    config = store_root / ".plan" / "config.toml"
    base = config.read_text(encoding="utf-8")
    for mode in ("off", "new", "all"):
        _set_mode(config, base, mode)
        assert tp("--json", "status").code == 0
    listed = tp("--json", "features").data
    rows = [row for row in listed["features"] if row["name"] == "require-parent"]
    assert [row["used"] for row in rows] == [True]
    _set_mode(config, base, "off")
    off_rows = [
        r for r in tp("--json", "features").data["features"] if r["name"] == "require-parent"
    ]
    assert [row["used"] for row in off_rows] == [False]
    _set_mode(config, base, "yes")
    refused = tp("--json", "status")
    assert refused.code == 1
    assert "require_parent" in refused.error["message"]
    assert "TOML" not in refused.error["message"]


def test_a_checkpoint_gating_a_milestone_is_not_an_orphan() -> None:
    gate = _task("C-0001", kind="checkpoint", depends_on=["M-0001"])
    bare = _task("C-0002", kind="checkpoint", depends_on=["T-0001"])
    tasks = _map(_milestone("M-0001"), _task("T-0001", parent="M-0001"), gate, bare)
    assert [task.id for task in orphans(tasks)] == ["C-0002"]
    refuse_clearing_parent(gate, tasks, "all")


def test_a_new_checkpoint_gating_a_milestone_is_exempt() -> None:
    tasks = _map(_milestone("M-0001"))
    gate = NewTask(title="Review", kind="checkpoint", depends_on=["M-0001"])
    refuse_new_orphans([gate], tasks, "new")
    batch = [
        NewTask(title="Phase", kind="milestone", key="p"),
        NewTask(title="Review", kind="checkpoint", depends_on=["p"]),
    ]
    refuse_new_orphans(batch, {}, "new")
    with pytest.raises(TpError):
        refuse_new_orphans([NewTask(title="Review", kind="checkpoint")], tasks, "new")
