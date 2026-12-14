"""M3: the core task commands through `main`: JSON envelope, exit codes, success and failure."""

import json
from pathlib import Path

import pytest

from taskplan.argv import hoist_global_flags, json_requested
from tests.helpers import Runner

# --- the contract -------------------------------------------------------------------------------


def test_global_flags_work_after_the_command(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("add", "Write parser", "--json")
    assert result.code == 0
    assert result.json()["ok"] is True
    assert result.data["id"] == "T-0001"


def test_tp_json_makes_json_the_default(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_JSON", "1")
    assert tp("status").json()["ok"] is True


def test_human_output_is_not_json(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("add", "Write parser")
    assert result.out == "T-0001\n"
    assert "T-0001" in tp("list").out


def test_quiet_prints_only_ids(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "One")
    tp("add", "Two")
    assert tp("list", "--quiet").out == "T-0001\nT-0002\n"


def test_quiet_outranks_tp_json_but_not_json(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_JSON", "1")
    assert tp("add", "One").data["id"] == "T-0001"
    assert tp("list", "-q").out == "T-0001\n"
    assert tp("list", "-q", "--json").data[0]["id"] == "T-0001"
    missing = tp("show", "T-0404", "-q")
    assert (missing.code, missing.out) == (4, "")
    assert "T-0404" in missing.err


def test_a_usage_error_is_exit_1_with_a_json_error(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "add", "x", "--bogus")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_no_store_is_exit_4(tp: Runner) -> None:
    result = tp("--json", "status")
    assert result.code == 4
    assert result.error["code"] == "E_NO_STORE"
    assert "tp init" in result.error["details"]["hint"]


def test_an_invalid_setting_is_exit_1(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_PREFIX", "bad prefix")
    result = tp("--json", "status")
    assert result.code == 1
    assert result.error["code"] == "E_VALIDATION"


def test_root_flag_finds_a_store_elsewhere(tp: Runner, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    assert tp("--root", str(other), "init").code == 0
    assert tp("add", "Elsewhere", "--root", str(other)).code == 0
    assert tp("--json", "--root", str(other), "list").data[0]["title"] == "Elsewhere"


def test_hoisting_stops_at_double_dash() -> None:
    assert hoist_global_flags(["add", "x", "--json", "--root", "r"]) == [
        "--json",
        "--root",
        "r",
        "add",
        "x",
    ]
    assert hoist_global_flags(["add", "--", "--json"]) == ["add", "--", "--json"]
    assert hoist_global_flags(["--root=r", "list"]) == ["--root=r", "list"]


def test_json_requested_prefers_the_last_flag() -> None:
    assert json_requested(["--json", "--no-json"], "1") is False
    assert json_requested([], "true") is True
    assert json_requested(["--", "--json"], None) is False
    assert json_requested(["-q"], "1") is False
    assert json_requested(["--quiet", "--json"], "1") is True
    assert json_requested(["--no-quiet"], "1") is True


# --- init and add -------------------------------------------------------------------------------


def test_init_twice_is_idempotent(tp: Runner) -> None:
    first = tp("--json", "init")
    second = tp("--json", "init")
    assert first.code == second.code == 0
    assert ".plan/tasks.jsonl" in first.data["created"]
    assert second.data["created"] == []


def test_add_records_every_field(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Auth", "--kind", "milestone")
    tp("add", "Base")
    result = tp(
        "--json", "--full", "add", "Session model", "--parent", "M-0001", "--dep", "T-0001",
        "--priority", "1", "--verify", "pytest -q", "--accept", "expires", "--accept", "refreshes", "--tag", "auth",
        "--meta", "points=3", "--meta", "owner=sam", "--desc", "Details here",
    )  # fmt: skip
    task = result.data
    assert task["id"] == "T-0002"
    assert task["parent"] == "M-0001"
    assert task["depends_on"] == ["T-0001"]
    assert task["priority"] == 1
    assert task["acceptance"] == ["expires", "refreshes"]
    assert task["meta"] == {"points": 3, "owner": "sam"}
    assert task["description"] == "Details here"


def test_milestones_and_tasks_have_separate_ids(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "M", "--kind", "milestone").out == "M-0001\n"
    assert tp("add", "T").out == "T-0001\n"


def test_add_desc_file(tp: Runner, store_root: Path) -> None:
    desc = store_root / "desc.md"
    desc.write_text("# Long\n\nbody\n", encoding="utf-8")
    assert (
        tp("--json", "--full", "add", "x", "--desc-file", str(desc)).data["description"]
        == "# Long\n\nbody\n"
    )


@pytest.mark.parametrize(
    ("args", "code", "error"),
    [
        (("add",), 1, "E_USAGE"),
        (("add", "x", "--dep", "T-404"), 4, "E_NOT_FOUND"),
        (("add", "x", "--parent", "T-404"), 4, "E_NOT_FOUND"),
        (("add", "x", "--doc", "D-404"), 4, "E_NOT_FOUND"),
        (("add", "x", "--meta", "novalue"), 1, "E_USAGE"),
        (("add", "x", "--desc", "a", "--desc-file", "f"), 1, "E_USAGE"),
    ],
)
def test_add_failures(
    tp: Runner, store_root: Path, args: tuple[str, ...], code: int, error: str
) -> None:
    del store_root
    result = tp("--json", *args)
    assert result.code == code
    assert result.error["code"] == error


def test_a_parent_must_be_a_milestone(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plain")
    result = tp("--json", "add", "Child", "--parent", "T-0001")
    assert result.code == 1
    assert "milestone" in result.error["message"]


def test_a_milestone_cannot_have_a_parent(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone")
    result = tp("--json", "add", "Nested", "--kind", "milestone", "--parent", "M-0001")
    assert result.code == 1


BULK = """
tasks:
  - key: auth
    title: Auth
    kind: milestone
  - key: session
    title: Session model
    parent: auth
    verify: pytest -q
  - title: OAuth callback
    parent: auth
    depends_on: [session]
"""


def test_add_from_file_resolves_keys(tp: Runner, store_root: Path) -> None:
    bulk = store_root / "tasks.yaml"
    bulk.write_text(BULK, encoding="utf-8")
    result = tp("--json", "--full", "add", "--from-file", str(bulk))
    assert result.code == 0
    assert result.data["keys"] == {"auth": "M-0001", "session": "T-0001"}
    created = {task["id"]: task for task in result.data["created"]}
    assert created["T-0002"]["depends_on"] == ["T-0001"]
    assert created["T-0002"]["parent"] == "M-0001"


def test_add_from_json_file(tp: Runner, store_root: Path) -> None:
    bulk = store_root / "tasks.json"
    bulk.write_text(
        json.dumps([{"title": "A"}, {"title": "B", "depends_on": ["T-0001"]}]), encoding="utf-8"
    )
    assert tp("add", "--from-file", str(bulk)).out == "T-0001\nT-0002\n"


def test_bulk_meta_is_a_mapping_or_key_value_strings(tp: Runner, store_root: Path) -> None:
    bulk = store_root / "tasks.yaml"
    content = (
        "- {title: A, meta: {owner: alice, size: 3}}\n- {title: B, meta: [owner=bob, size=5]}\n"
    )
    bulk.write_text(content, encoding="utf-8")
    created = tp("--json", "--full", "add", "--from-file", str(bulk)).data["created"]
    assert [task["meta"] for task in created] == [
        {"owner": "alice", "size": 3},
        {"owner": "bob", "size": 5},
    ]


@pytest.mark.parametrize(
    "content",
    [
        "- {title: A, key: a, depends_on: [b]}\n- {title: B, key: b, depends_on: [a]}\n",
        "- {title: A, key: a}\n- {title: B, key: a}\n",
        "- {title: A, unknown_field: 1}\n",
        "just a string\n",
        "- {title: A, meta: [owner]}\n",
        "- {title: A, meta: [1]}\n",
    ],
    ids=["cycle", "duplicate-key", "unknown-field", "not-a-list", "meta-no-equals", "meta-not-str"],
)
def test_a_bad_bulk_file_adds_nothing(tp: Runner, store_root: Path, content: str) -> None:
    bulk = store_root / "tasks.yaml"
    bulk.write_text(content, encoding="utf-8")
    result = tp("--json", "add", "--from-file", str(bulk))
    assert result.code == 1
    assert tp("--json", "list").data == []


# --- lifecycle ----------------------------------------------------------------------------------


def test_start_block_unblock_cancel(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    started = tp("--json", "--full", "start", "T-0001").data
    assert started["status"] == "doing"
    assert started["started_at"]
    blocked = tp("--json", "--full", "block", "T-0001", "--reason", "needs creds").data
    assert blocked["blocked_reason"] == "needs creds"
    assert tp("--json", "unblock", "T-0001").data["status"] == "todo"
    cancelled = tp("--json", "--full", "cancel", "T-0001", "--reason", "dropped").data
    assert cancelled["status"] == "cancelled"
    assert cancelled["notes"][-1]["text"] == "cancelled: dropped"


@pytest.mark.parametrize("command", ["block", "cancel", "reopen"])
def test_a_reason_is_required(tp: Runner, store_root: Path, command: str) -> None:
    del store_root
    tp("add", "Work")
    result = tp("--json", command, "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_start_refuses_unfinished_dependencies_unless_forced(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "First")
    tp("add", "Second", "--dep", "T-0001")
    refused = tp("--json", "start", "T-0002")
    assert refused.code == 1
    assert refused.error["code"] == "E_DEPS_NOT_DONE"
    assert tp("--json", "start", "T-0002", "--force").data["status"] == "doing"


def test_force_start_does_not_close_a_blocked_task(tp: Runner, store_root: Path) -> None:
    """--force-start closes a todo task directly, never a blocked one; its blocker stands."""
    del store_root
    tp("add", "Work", "--kind", "chore")
    tp("start", "T-0001")
    tp("block", "T-0001", "--reason", "needs creds")
    result = tp("--json", "done", "T-0001", "--force-start")
    assert result.code == 1
    assert result.error["code"] == "E_TRANSITION"
    assert "tp task start ID" in result.error["details"]["hint"]
    assert "--force-start" not in result.error["details"]["hint"]
    assert tp("--json", "show", "T-0001").data["status"] == "blocked"


def test_an_illegal_transition_is_e_transition(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    tp("cancel", "T-0001", "--reason", "no")
    result = tp("--json", "start", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_TRANSITION"


def test_unblock_needs_a_blocked_task(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    assert tp("--json", "unblock", "T-0001").error["code"] == "E_TRANSITION"


def test_reopen_needs_a_done_task(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work", "--kind", "chore")
    assert tp("--json", "reopen", "T-0001", "--reason", "x").code == 1
    tp("start", "T-0001")
    assert tp("done", "T-0001").code == 0
    reopened = tp("--json", "--full", "reopen", "T-0001", "--reason", "regressed").data
    assert reopened["status"] == "todo"
    assert reopened["done_at"] is None


def test_note_appends(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Work")
    tp("note", "T-0001", "first")
    notes = tp("--json", "--full", "note", "T-0001", "second").data["notes"]
    assert [note["text"] for note in notes] == ["first", "second"]
    assert tp("--json", "note", "T-0001", "  ").error["code"] == "E_USAGE"


@pytest.mark.parametrize("command", ["start", "show", "unblock", "verify"])
def test_an_unknown_id_is_exit_4(tp: Runner, store_root: Path, command: str) -> None:
    del store_root
    result = tp("--json", command, "T-404")
    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"


# --- edit ---------------------------------------------------------------------------------------


def test_edit_updates_fields(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Base")
    tp("add", "Work", "--accept", "a")
    result = tp(
        "--json", "--full", "edit", "T-0002", "--title", "Renamed", "--priority", "0",
        "--verify", "pytest", "--add-dep", "T-0001", "--add-accept", "b", "--add-file", "src/x.py", "--meta", "k=v",
        "--tag", "t",
    )  # fmt: skip
    task = result.data
    assert (task["title"], task["priority"], task["verify"]) == ("Renamed", 0, "pytest")
    assert task["depends_on"] == ["T-0001"]
    assert task["acceptance"] == ["a", "b"]
    assert task["files"] == ["src/x.py"]
    assert task["meta"] == {"k": "v"}
    assert task["tags"] == ["t"]
    cleared = tp("--json", "--full", "edit", "T-0002", "--verify", "", "--rm-dep", "T-0001").data
    assert cleared["verify"] is None
    assert cleared["depends_on"] == []


def test_rm_accept_rewords_a_criterion_and_the_log_keeps_the_old_one(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Work", "--accept", "expires after 24h", "--accept", "refreshes")
    reworded = tp(
        "--json", "--full", "edit", "T-0001",
        "--rm-accept", "expires after 24h", "--add-accept", "expires after 12h",
    ).data  # fmt: skip
    assert reworded["acceptance"] == ["refreshes", "expires after 12h"]
    event = tp("--json", "log", "--task", "T-0001").data[-1]
    assert event["before"]["acceptance"] == ["expires after 24h", "refreshes"]
    assert event["after"]["acceptance"] == ["refreshes", "expires after 12h"]
    removed = tp("--json", "--full", "edit", "T-0001", "--rm-accept", "refreshes").data
    assert removed["acceptance"] == ["expires after 12h"]


def test_rm_accept_of_no_criterion_refuses_and_changes_nothing(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Work", "--accept", "expires after 24h")
    result = tp("--json", "edit", "T-0001", "--rm-accept", "expires after 24", "--title", "New")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert result.error["details"]["missing"] == ["expires after 24"]
    task = tp("--json", "show", "T-0001").data
    assert (task["title"], task["acceptance"]) == ("Work", ["expires after 24h"])


def test_edit_parent_moves_a_task_and_keeps_its_id(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Old", "--kind", "milestone")
    tp("add", "New", "--kind", "milestone")
    tp("add", "Work", "--parent", "M-0001")
    moved = tp("--json", "--full", "edit", "T-0001", "--parent", "M-0002").data
    assert (moved["id"], moved["parent"]) == ("T-0001", "M-0002")
    event = tp("--json", "log", "--task", "T-0001").data[-1]
    assert event["action"] == "edit"
    assert (event["before"]["parent"], event["after"]["parent"]) == ("M-0001", "M-0002")
    assert tp("--json", "--full", "edit", "T-0001", "--no-parent").data["parent"] is None
    assert tp("check").code == 0


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (("T-0002", "--parent", "T-0001"), "E_VALIDATION"),
        (("M-0001", "--parent", "M-0002"), "E_VALIDATION"),
        (("T-0002", "--parent", "M-0404"), "E_NOT_FOUND"),
        (("T-0002", "--parent", "M-0002", "--no-parent"), "E_USAGE"),
    ],
)
def test_edit_parent_follows_the_add_rules(
    tp: Runner, store_root: Path, args: tuple[str, ...], code: str
) -> None:
    del store_root
    tp("add", "One", "--kind", "milestone")
    tp("add", "Two", "--kind", "milestone")
    tp("add", "Work", "--parent", "M-0001")
    tp("add", "Other")
    assert tp("--json", "edit", *args).error["code"] == code
    assert tp("--json", "show", "T-0001").data["parent"] == "M-0001"


def test_an_open_task_cannot_join_a_closed_milestone(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Loose", "--kind", "chore")
    tp("add", "Shipped", "--kind", "milestone", "--verify", "raise SystemExit(0)")
    assert tp("done", "M-0001").code == 0
    refused = tp("--json", "edit", "T-0001", "--parent", "M-0001")
    assert refused.error["code"] == "E_VALIDATION"
    assert "tp task reopen M-0001" in refused.error["details"]["hint"]
    assert tp("--json", "add", "Late", "--parent", "M-0001").error["code"] == "E_VALIDATION"
    tp("cancel", "T-0001", "--reason", "dropped")
    assert tp("--json", "--full", "edit", "T-0001", "--parent", "M-0001").data["parent"] == "M-0001"


def test_edit_rejects_a_cycle(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A")
    tp("add", "B", "--dep", "T-0001")
    result = tp("--json", "edit", "T-0001", "--add-dep", "T-0002")
    assert result.code == 1
    assert "cycle" in result.error["message"]


def test_edit_with_nothing_to_change_is_a_usage_error(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A")
    assert tp("--json", "edit", "T-0001").error["code"] == "E_USAGE"


# --- show, list, status, log --------------------------------------------------------------------


def test_show_includes_derived_fields(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone")
    tp("add", "A", "--parent", "M-0001")
    tp("add", "B", "--dep", "T-0001")
    shown = tp("--json", "show", "T-0002").data
    assert shown["ready"] is False
    assert shown["waiting_on"] == ["T-0001"]
    assert tp("--json", "show", "M-0001").data["children"] == ["T-0001"]
    assert "B" in tp("show", "T-0002").out


def _ids(tp: Runner, *args: str) -> list[str]:
    return [task["id"] for task in tp("--json", "list", *args).data]


def test_list_filters(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone")
    tp("add", "A", "--parent", "M-0001", "--tag", "x")
    tp("add", "B", "--kind", "bug")
    tp("start", "T-0002")

    assert _ids(
        tp,
    ) == ["M-0001", "T-0001", "T-0002"]
    assert _ids(tp, "--status", "doing") == ["T-0002"]
    assert _ids(tp, "--status", "doing", "--status", "todo") == ["M-0001", "T-0001", "T-0002"]
    assert _ids(tp, "--kind", "bug") == ["T-0002"]
    assert _ids(tp, "--parent", "M-0001") == ["T-0001"]
    assert _ids(tp, "--tag", "x") == ["T-0001"]
    assert _ids(tp, "--ready") == ["T-0001"]
    assert _ids(tp, "--limit", "1") == ["M-0001"]


def test_list_fail_empty_is_exit_3(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("list", "--fail-empty").code == 3
    assert tp("list").code == 0


def test_status_summarizes(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A")
    tp("add", "B")
    tp("add", "C")
    tp("start", "T-0001")
    tp("block", "T-0003", "--reason", "waiting")
    data = tp("--json", "status").data
    assert data["total"] == 3
    assert data["counts"]["doing"] == 1
    assert data["doing"] == ["T-0001"]
    assert data["ready"] == 1
    assert data["next"] == "T-0002"
    assert data["blocked"] == [{"id": "T-0003", "title": "C", "reason": "waiting"}]
    assert "blocked T-0003" in tp("status").out


def test_log_records_every_mutation(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A")
    tp("add", "B")
    tp("start", "T-0001")
    events = tp("--json", "log").data
    assert [(event["action"], event["target"]) for event in events] == [
        ("add", "T-0001"),
        ("add", "T-0002"),
        ("start", "T-0001"),
    ]
    assert all(event["actor"] == "agent" for event in events)
    assert len(tp("--json", "log", "--task", "T-0001").data) == 2
    assert tp("--json", "log", "--since", "2999-01-01").data == []


def test_actor_comes_from_tp_actor(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_ACTOR", "claude")
    tp("add", "A")
    assert tp("--json", "log").data[0]["actor"] == "claude"
