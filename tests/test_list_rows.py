"""`tp task list` writes rows, lists open tasks by default, and the not-found hint names `tp status`.

Without `--full`, `tp task list --json` writes one row per task: `id`, `title`, `kind`, `status`,
`parent` and `priority`, and `owner` only when the task is the owner's. `--full-rows` writes lean
task objects instead, and the global `--full` whole tasks, as 0.9.0 did. With no status filter
`tp task list` lists the open tasks (`todo`, `doing`, `blocked`) as a table and as JSON alike; `--all`
lists every status, and an explicit `--status` wins over both.

The store (`mixed`) holds a milestone and one task in each status:

    M-0001  Ship it       milestone  todo
    T-0001  Parser        done       under M-0001, with a description
    T-0002  Lexer         doing      under M-0001
    T-0003  Creds         blocked
    T-0004  Dropped       cancelled
    T-0005  Pick vendor   todo       the owner's
    T-0006  Plain         todo       with a description
"""

from pathlib import Path
from typing import Any

import pytest

from taskplan.commands.args import lean_task_data, task_data
from taskplan.models import Task
from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

OPEN_IDS = ["M-0001", "T-0002", "T-0003", "T-0005", "T-0006"]
EVERY_ID = ["M-0001", "T-0001", "T-0002", "T-0003", "T-0004", "T-0005", "T-0006"]
ROW_FIELDS = {"id", "title", "kind", "status", "parent", "priority"}


@pytest.fixture
def mixed(tp: Runner, store_root: Path) -> Path:
    """Build the store the module docstring draws; return its root."""
    steps = [
        ("add", "Ship it", "--kind", "milestone"),
        ("add", "Parser", "--parent", "M-0001", "--verify", OK_CMD, "--desc", "Parse it all."),
        ("add", "Lexer", "--parent", "M-0001", "--verify", OK_CMD),
        ("add", "Creds", "--verify", OK_CMD),
        ("add", "Dropped", "--verify", OK_CMD),
        ("add", "Pick vendor", "--owner", "human"),
        ("add", "Plain", "--verify", OK_CMD, "--desc", "Only words."),
        ("start", "T-0001"),
        ("done", "T-0001"),
        ("start", "T-0002"),
        ("block", "T-0003", "--reason", "no creds"),
        ("cancel", "T-0004", "--reason", "dropped"),
    ]
    for step in steps:
        result = tp(*step)
        assert result.code == 0, (step, result.err)
    return store_root


def _stored(root: Path) -> dict[str, Task]:
    """Return every task in the store at `root`, by id."""
    return {task.id: task for task in Store.at(root).load_tasks()}


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    """Return the ids of `rows`, in order."""
    return [row["id"] for row in rows]


def _table_ids(out: str) -> list[str]:
    """Return the ids of the store that a human table shows."""
    return [task_id for task_id in EVERY_ID if task_id in out]


# --- rows ----------------------------------------------------------------------------------------


def test_json_writes_one_row_per_task(tp: Runner, mixed: Path) -> None:
    del mixed
    rows = tp("--json", "list").data
    lexer = next(row for row in rows if row["id"] == "T-0002")
    assert lexer == {
        "id": "T-0002",
        "title": "Lexer",
        "kind": "task",
        "status": "doing",
        "parent": "M-0001",
        "priority": 2,
    }


def test_every_row_holds_the_row_fields_and_owner_only_when_human(tp: Runner, mixed: Path) -> None:
    del mixed
    rows = tp("--json", "list", "--all").data
    for row in rows:
        expected = ROW_FIELDS | {"owner"} if row["id"] == "T-0005" else ROW_FIELDS
        assert set(row) == expected, row
    vendor = next(row for row in rows if row["id"] == "T-0005")
    assert vendor["owner"] == "human"
    assert next(row for row in rows if row["id"] == "T-0006")["parent"] is None


def test_a_row_holds_no_description(tp: Runner, mixed: Path) -> None:
    del mixed
    out = tp("--json", "list", "--all").out
    assert "Parse it all." not in out
    assert "Only words." not in out


def test_full_rows_writes_lean_task_objects(tp: Runner, mixed: Path) -> None:
    stored = _stored(mixed)
    rows = tp("--json", "list", "--full-rows").data
    assert _ids(rows) == OPEN_IDS
    assert rows == [lean_task_data(stored[task_id]) for task_id in OPEN_IDS]
    plain = rows[-1]
    assert plain["description"] == "Only words."
    assert all(value not in (None, "", [], {}) for value in plain.values())


def test_full_writes_whole_tasks_as_before(tp: Runner, mixed: Path) -> None:
    stored = _stored(mixed)
    rows = tp("--json", "--full", "list", "--all").data
    assert rows == [task_data(stored[task_id]) for task_id in EVERY_ID]
    assert tp("--json", "--full", "list", "--full-rows").data == [
        task_data(stored[task_id]) for task_id in OPEN_IDS
    ]


def test_quiet_still_prints_only_ids(tp: Runner, mixed: Path) -> None:
    del mixed
    assert tp("list", "--quiet").out == "".join(f"{task_id}\n" for task_id in OPEN_IDS)


# --- the open default ----------------------------------------------------------------------------


def test_no_status_filter_lists_open_tasks_as_json(tp: Runner, mixed: Path) -> None:
    del mixed
    rows = tp("--json", "list").data
    assert _ids(rows) == OPEN_IDS
    assert {row["status"] for row in rows} == {"todo", "doing", "blocked"}


def test_no_status_filter_lists_open_tasks_as_a_table(tp: Runner, mixed: Path) -> None:
    del mixed
    result = tp("list")
    assert result.code == 0
    assert _table_ids(result.out) == OPEN_IDS


def test_all_lists_every_status_in_both_modes(tp: Runner, mixed: Path) -> None:
    del mixed
    assert _ids(tp("--json", "list", "--all").data) == EVERY_ID
    assert _table_ids(tp("list", "--all").out) == EVERY_ID


@pytest.mark.parametrize("extra", [(), ("--all",)])
def test_an_explicit_status_wins(tp: Runner, mixed: Path, extra: tuple[str, ...]) -> None:
    del mixed
    assert _ids(tp("--json", "list", "--status", "done", *extra).data) == ["T-0001"]
    cancelled = tp("--json", "list", "--status", "cancelled", "--status", "doing", *extra).data
    assert _ids(cancelled) == ["T-0002", "T-0004"]


def test_other_filters_apply_within_the_open_tasks(tp: Runner, mixed: Path) -> None:
    del mixed
    assert _ids(tp("--json", "list", "--parent", "M-0001").data) == ["T-0002"]
    assert _ids(tp("--json", "list", "--parent", "M-0001", "--all").data) == ["T-0001", "T-0002"]
    assert _ids(tp("--json", "list", "--limit", "2").data) == ["M-0001", "T-0002"]


def test_ready_is_the_same_with_or_without_all(tp: Runner, mixed: Path) -> None:
    del mixed
    ready = _ids(tp("--json", "list", "--ready").data)
    assert ready
    assert "T-0006" in ready
    assert ready == _ids(tp("--json", "list", "--ready", "--all").data)


def test_parked_tasks_are_open_and_parked_still_filters(tp: Runner, mixed: Path) -> None:
    del mixed
    assert tp("park", "T-0006", "--reason", "later").code == 0
    assert _ids(tp("--json", "list", "--parked").data) == ["T-0006"]
    assert "T-0006" in _ids(tp("--json", "list").data)


def test_fail_empty_counts_only_what_is_listed(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Chore", "--kind", "chore").code == 0
    assert tp("start", "T-0001").code == 0
    assert tp("done", "T-0001").code == 0
    assert tp("list", "--fail-empty").code == 3
    assert tp("list", "--all", "--fail-empty").code == 0


# --- across projects -----------------------------------------------------------------------------


@pytest.fixture
def estate(tp: Runner, tmp_path: Path) -> Path:
    """Register `home` and `api`, each holding one done task and one open one; return api's root."""
    assert tp("init", "--register", "home").code == 0
    assert tp("add", "Home open", "--verify", OK_CMD).code == 0
    assert tp("add", "Home shipped", "--kind", "chore").code == 0
    assert tp("start", "T-0002").code == 0
    assert tp("done", "T-0002").code == 0
    api = tmp_path / "elsewhere" / "api"
    api.mkdir(parents=True)
    assert tp("init", "--root", str(api), "--prefix", "B", "--register", "api").code == 0
    assert tp("--project", "api", "add", "Api shipped", "--kind", "chore").code == 0
    assert tp("--project", "api", "add", "Api owner", "--owner", "human").code == 0
    assert tp("--project", "api", "start", "B-0001").code == 0
    assert tp("--project", "api", "done", "B-0001").code == 0
    return api


def test_all_projects_lists_open_tasks_as_rows(tp: Runner, estate: Path) -> None:
    del estate
    tasks = tp("list", "--all-projects", "--json").data["tasks"]
    assert _ids(tasks) == ["api:B-0002", "home:T-0001"]
    owner = tasks[0]
    assert owner == {
        "id": "api:B-0002",
        "title": "Api owner",
        "kind": "task",
        "status": "todo",
        "parent": None,
        "priority": 2,
        "owner": "human",
        "project": "api",
        "ready": False,  # the owner's task is never ready for an agent
    }


def test_all_projects_all_lists_every_status(tp: Runner, estate: Path) -> None:
    del estate
    tasks = tp("list", "--all-projects", "--all", "--json").data["tasks"]
    assert _ids(tasks) == ["api:B-0001", "api:B-0002", "home:T-0001", "home:T-0002"]
    done = tp("list", "--all-projects", "--status", "done", "--json").data["tasks"]
    assert _ids(done) == ["api:B-0001", "home:T-0002"]


def test_all_projects_table_follows_the_same_rule(tp: Runner, estate: Path) -> None:
    del estate
    table = tp("list", "--all-projects").out
    assert "home:T-0001" in table
    assert "home:T-0002" not in table
    assert "home:T-0002" in tp("list", "--all-projects", "--all").out


def test_all_projects_full_rows_and_full(tp: Runner, estate: Path) -> None:
    del estate
    lean = tp("list", "--all-projects", "--full-rows", "--json").data["tasks"][1]
    assert lean["id"] == "home:T-0001"
    assert lean["verify"] == OK_CMD
    assert "description" not in lean
    whole = tp("--full", "list", "--all-projects", "--json").data["tasks"][1]
    assert whole["description"] == ""
    assert whole["acceptance"] == []


# --- the not-found hint --------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["show", "start", "trailer"])
def test_not_found_hint_names_status_not_list(tp: Runner, store_root: Path, command: str) -> None:
    del store_root
    error = tp("--json", command, "T-0404").error
    assert error["code"] == "E_NOT_FOUND"
    hint = error["details"]["hint"]
    assert "tp status" in hint
    assert "tp task list" not in hint
