"""M2: init, atomic writes, locking, id allocation, unknown-field round-trip, and `tp store check`."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.config import PROJECT_FIELDS
from taskplan.errors import ErrorCode, TpError
from taskplan.graph import check_tasks, find_cycle
from taskplan.init_store import init_store
from taskplan.models import Kind, Status, Task
from taskplan.store import (
    Store,
    StorePaths,
    atomic_write_text,
    find_root,
    next_id,
    resolve_root,
    serialize_tasks,
)
from tests.helpers import FixedClock, Runner

STAMP = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
WRITERS = 6


def make(task_id: str, **fields: object) -> Task:
    data: dict[str, object] = {
        "id": task_id,
        "title": f"Task {task_id}",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    data.update(fields)
    return Task.model_validate(data)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    init_store(tmp_path, None, PROJECT_FIELDS)
    return Store.at(tmp_path, lock_timeout=2)


# --- init -------------------------------------------------------------------------------------


def test_init_creates_the_layout(tmp_path: Path) -> None:
    result = init_store(tmp_path, "TASK", PROJECT_FIELDS)
    paths = StorePaths.for_root(tmp_path)
    for path in (paths.config, paths.tasks, paths.events, paths.gitignore):
        assert path.is_file()
    assert paths.docs.is_dir()
    assert 'prefix = "TASK"' in paths.config.read_text(encoding="utf-8")
    assert ".lock" in paths.gitignore.read_text(encoding="utf-8")
    assert ".plan/config.toml" in result.created


def test_init_is_idempotent(tmp_path: Path) -> None:
    init_store(tmp_path, None, PROJECT_FIELDS)
    (tmp_path / ".plan" / "tasks.jsonl").write_text("keep\n", encoding="utf-8")
    again = init_store(tmp_path, None, PROJECT_FIELDS)
    assert again.created == []
    assert (tmp_path / ".plan" / "tasks.jsonl").read_text(encoding="utf-8") == "keep\n"


def test_init_updates_only_the_prefix(tmp_path: Path) -> None:
    init_store(tmp_path, None, PROJECT_FIELDS)
    result = init_store(tmp_path, "X", PROJECT_FIELDS)
    assert result.updated == [".plan/config.toml"]
    assert 'prefix = "X"' in (tmp_path / ".plan" / "config.toml").read_text(encoding="utf-8")


def test_the_store_is_found_by_walking_up(tmp_path: Path) -> None:
    init_store(tmp_path, None, PROJECT_FIELDS)
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert find_root(deep) == tmp_path.resolve()
    assert resolve_root(None, deep) == tmp_path.resolve()


def test_no_store_is_not_found(tmp_path: Path) -> None:
    with pytest.raises(TpError) as raised:
        resolve_root(None, tmp_path)
    assert raised.value.code is ErrorCode.E_NO_STORE
    assert raised.value.exit_code == 4
    with pytest.raises(TpError) as missing:
        resolve_root(tmp_path / "nowhere", tmp_path)
    assert "tp init" in (missing.value.hint or "")


# --- writes -----------------------------------------------------------------------------------


def test_atomic_write_leaves_no_temp_files(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    atomic_write_text(target, "one\n")
    atomic_write_text(target, "two\n")
    assert target.read_text(encoding="utf-8") == "two\n"
    assert [path.name for path in tmp_path.iterdir()] == ["file.txt"]


def test_tasks_are_sorted_by_id_one_compact_object_per_line() -> None:
    text = serialize_tasks([make("T-0010"), make("T-0002"), make("M-0001", kind=Kind.milestone)])
    lines = text.splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["M-0001", "T-0002", "T-0010"]
    assert all(": " not in line for line in lines)
    assert list(json.loads(lines[1]))[:3] == ["id", "title", "kind"]


def test_a_transaction_writes_tasks_and_events(store: Store) -> None:
    with store.transaction("tester", FixedClock()) as tx:
        tx.add(make("T-0001"))
    assert [task.id for task in store.load_tasks()] == ["T-0001"]
    events = store.load_events()
    assert [(event.actor, event.action, event.target) for event in events] == [
        ("tester", "add", "T-0001")
    ]


def test_an_update_event_records_only_changed_fields(store: Store) -> None:
    with store.transaction("tester") as tx:
        tx.add(make("T-0001"))
    with store.transaction("tester") as tx:
        tx.replace(tx.get("T-0001").updated({"priority": 0}), "edit")
    event = store.load_events()[-1]
    assert event.before == {"priority": 2}
    assert event.after == {"priority": 0}


def _add_then_fail(store: Store) -> None:
    """Add a task inside a transaction, then raise before it commits."""
    with store.transaction("tester") as tx:
        tx.add(make("T-0001"))
        msg = "interrupted"
        raise RuntimeError(msg)


def test_a_failed_transaction_writes_nothing(store: Store) -> None:
    before = store.paths.tasks.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError):
        _add_then_fail(store)
    assert store.paths.tasks.read_text(encoding="utf-8") == before
    assert store.load_events() == []


def test_unknown_fields_round_trip_through_the_store(store: Store) -> None:
    line = make("T-0001").model_dump(mode="json") | {"from_the_future": [1, 2]}
    store.paths.tasks.write_text(json.dumps(line) + "\n", encoding="utf-8")
    with store.transaction("tester") as tx:
        tx.replace(tx.get("T-0001").updated({"title": "renamed"}), "edit")
    saved = json.loads(store.paths.tasks.read_text(encoding="utf-8"))
    assert saved["from_the_future"] == [1, 2]
    assert saved["title"] == "renamed"


def test_a_corrupt_line_is_reported_with_its_number(store: Store) -> None:
    store.paths.tasks.write_text(make("T-0001").model_dump_json() + "\n{nope\n", encoding="utf-8")
    with pytest.raises(TpError) as raised:
        store.load_tasks()
    assert raised.value.code is ErrorCode.E_CORRUPT
    assert raised.value.exit_code == 5
    assert raised.value.details["line"] == 2


# --- ids --------------------------------------------------------------------------------------


def test_ids_are_monotonic_per_prefix() -> None:
    assert next_id([], "T") == "T-0001"
    assert next_id(["T-0001", "T-0007", "M-0009"], "T") == "T-0008"
    assert next_id(["T-0001", "M-0009"], "M") == "M-0010"
    assert next_id(["T-001", "T-012"], "T") == "T-0013", "an older store continues at 4 digits"


def test_ids_are_never_reused_after_a_gap(store: Store) -> None:
    with store.transaction("t") as tx:
        tx.add(make("T-0005"))
        assert tx.allocate_id("T") == "T-0006"


# --- locking ----------------------------------------------------------------------------------

HOLD_LOCK = """
import sys, time
from filelock import FileLock
lock = FileLock(sys.argv[1])
lock.acquire()
print("held", flush=True)
time.sleep(30)
"""


def test_a_held_lock_is_reported_as_locked(store: Store) -> None:
    argv = [sys.executable, "-c", HOLD_LOCK, str(store.paths.lock)]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as holder:  # noqa: S603 - fixed argv
        try:
            assert holder.stdout is not None
            assert holder.stdout.readline().strip() == "held"
            impatient = Store(store.paths, lock_timeout=0.2)
            with pytest.raises(TpError) as raised:
                impatient.load_tasks()
        finally:
            holder.kill()
    assert raised.value.code is ErrorCode.E_LOCKED
    assert raised.value.exit_code == 5


def test_concurrent_adds_get_unique_ids(tmp_path: Path) -> None:
    init_store(tmp_path, None, PROJECT_FIELDS)
    argv = [sys.executable, "-m", "taskplan", "--root", str(tmp_path), "--json", "add"]
    procs = [
        subprocess.Popen([*argv, f"task {n}"], stdout=subprocess.PIPE, text=True, encoding="utf-8")  # noqa: S603
        for n in range(WRITERS)
    ]
    outputs = [proc.communicate(timeout=60)[0] for proc in procs]
    assert [proc.returncode for proc in procs] == [0] * WRITERS
    ids = sorted(json.loads(out)["data"]["id"] for out in outputs)
    assert ids == [f"T-{n:04d}" for n in range(1, WRITERS + 1)]
    saved = Store.at(tmp_path).load_tasks()
    assert sorted(task.id for task in saved) == ids
    assert len(Store.at(tmp_path).load_events()) == WRITERS


# --- check ------------------------------------------------------------------------------------


def test_find_cycle_names_the_loop() -> None:
    tasks = {
        "T-0001": make("T-0001", depends_on=["T-0003"]),
        "T-0002": make("T-0002", depends_on=["T-0001"]),
        "T-0003": make("T-0003", depends_on=["T-0002"]),
        "T-0004": make("T-0004"),
    }
    cycle = find_cycle(tasks)
    assert cycle is not None
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {"T-0001", "T-0002", "T-0003"}


def test_an_acyclic_graph_has_no_cycle() -> None:
    tasks = {"T-0001": make("T-0001"), "T-0002": make("T-0002", depends_on=["T-0001"])}
    assert find_cycle(tasks) is None


def test_check_reports_dangling_references_and_nesting() -> None:
    tasks = {
        "M-0001": make("M-0001", kind=Kind.milestone, parent="T-0001"),
        "T-0001": make("T-0001", depends_on=["T-404"], docs=["D-404"], parent="M-404"),
        "T-0002": make("T-0002", parent="T-0001"),
        "T-0003": make("T-0003", status=Status.done, depends_on=["T-0004"]),
        "T-0004": make("T-0004"),
    }
    codes = sorted(problem.code for problem in check_tasks(tasks, set()))
    assert codes == [
        "dangling-dep",
        "dangling-doc",
        "dangling-parent",
        "done-before-dep",
        "nested-milestone",
        "parent-not-milestone",
        "parent-not-milestone",
    ]


def test_check_command_passes_on_a_clean_store(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "One")
    result = tp("--json", "check")
    assert result.code == 0
    assert result.data == {"problems": [], "tasks": 1}


def test_check_command_fails_on_a_cycle(tp: Runner, store_root: Path) -> None:
    lines = [
        make("T-0001", depends_on=["T-0002"]).model_dump_json(),
        make("T-0002", depends_on=["T-0001"]).model_dump_json(),
    ]
    (store_root / ".plan" / "tasks.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = tp("check", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_CHECK_FAILED"
    assert [problem["code"] for problem in result.error["details"]["problems"]] == ["cycle"]


def test_check_command_reports_schema_errors(tp: Runner, store_root: Path) -> None:
    (store_root / ".plan" / "tasks.jsonl").write_text('{"id": "bad"}\n', encoding="utf-8")
    result = tp("check")
    assert result.code == 1
    assert "schema" in result.err
