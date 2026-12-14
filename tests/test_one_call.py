"""One call per step: `tp task next --start` claims the next task, `tp task done` names the one after it.

`tp task next --start` claims the task `tp task next` would print exactly as `tp task start ID` would: the same
refusals and error codes, the same preflight, `--branch` to cut its branch. It prints the lean task,
now doing (`--full`: the whole task), or with `--brief` what `tp task brief ID` prints. `tp task done` and
`tp task approve` add `next` to their acknowledgement, the id and title `tp task next` would print, or null
with `waiting` holding the non-empty members of the details `tp task next` gives with exit 3.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from taskplan.commands.args import lean_task_data, task_data
from taskplan.models import Task
from taskplan.store import Store
from tests.gitrepo import commit_all, git, give_git_identity, hide_git_config, init_repo, needs_git
from tests.gitrepo import write as write_file
from tests.helpers import OK_CMD, Runner


@pytest.fixture(autouse=True)
def _no_tty_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the terminal check off, so `approve` runs as a person."""
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")


def _stored(root: Path, task_id: str) -> Task:
    """Return the task `task_id` as the store holds it."""
    tasks = {task.id: task for task in Store.at(root).load_tasks()}
    return tasks[task_id]


def _store_bytes(root: Path) -> bytes:
    """Return the task file's bytes, to show a refusal changed nothing."""
    return (root / ".plan" / "tasks.jsonl").read_bytes()


def _add(tp: Runner, title: str, *extra: str) -> None:
    """Add a task with a passing verify command."""
    assert tp("add", title, "--verify", OK_CMD, *extra).code == 0


def _configure(root: Path, text: str) -> None:
    """Append `text` to the store's config file."""
    with (root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(text)


def _require_all_parents(root: Path) -> None:
    """Set `require_parent = "all"`, so an orphan holds the reconcile guard."""
    config = root / ".plan" / "config.toml"
    lines = [
        line
        for line in config.read_text(encoding="utf-8").splitlines()
        if not line.startswith("require_parent")
    ]
    lines.append('require_parent = "all"')
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --- tp task next --start ---------------------------------------------------------------------------


def test_next_start_claims_the_task_next_would_print(tp: Runner, store_root: Path) -> None:
    _add(tp, "Later work", "--priority", "3")
    _add(tp, "Urgent work", "--priority", "1")
    expected = tp("--json", "next").data["id"]
    assert expected == "T-0002"
    result = tp("--json", "next", "--start")
    assert result.code == 0
    stored = _stored(store_root, "T-0002")
    assert str(stored.status) == "doing"
    assert result.data == lean_task_data(stored)
    assert str(_stored(store_root, "T-0001").status) == "todo"


def test_next_start_full_prints_the_whole_task(tp: Runner, store_root: Path) -> None:
    _add(tp, "Write the parser", "--desc", "A long description.")
    result = tp("--json", "--full", "next", "--start")
    assert result.code == 0
    assert result.data == task_data(_stored(store_root, "T-0001"))


def test_next_start_keeps_the_parent_filter(tp: Runner, store_root: Path) -> None:
    _add(tp, "Loose end", "--priority", "1")
    assert tp("add", "Core", "--kind", "milestone").code == 0
    _add(tp, "Child", "--parent", "M-0001", "--priority", "3")
    result = tp("--json", "next", "--start", "--parent", "M-0001")
    assert result.code == 0
    assert result.data["id"] == "T-0002"
    assert str(_stored(store_root, "T-0002").status) == "doing"


def test_next_start_with_nothing_ready_exits_3_with_the_details(
    tp: Runner, store_root: Path
) -> None:
    _add(tp, "Stuck work")
    assert tp("block", "T-0001", "--reason", "waiting on the vendor").code == 0
    plain = tp("--json", "next")
    before = _store_bytes(store_root)
    result = tp("--json", "next", "--start")
    assert result.code == 3
    assert result.error["code"] == "E_EMPTY"
    assert result.error["details"] == plain.error["details"]
    assert result.error["details"]["blocked"] == ["T-0001"]
    assert _store_bytes(store_root) == before


def test_next_start_refuses_an_unreconciled_plan_as_start_does(
    tp: Runner, store_root: Path
) -> None:
    _add(tp, "Orphan")
    _require_all_parents(store_root)
    started = tp("--json", "start", "T-0001")
    before = _store_bytes(store_root)
    result = tp("--json", "next", "--start")
    assert result.code == started.code == 1
    assert result.error["code"] == started.error["code"] == "E_UNRECONCILED"
    assert _store_bytes(store_root) == before


@pytest.mark.parametrize("flag", ["--branch", "--brief"])
def test_branch_and_brief_need_start(tp: Runner, store_root: Path, flag: str) -> None:
    _add(tp, "Write the parser")
    before = _store_bytes(store_root)
    result = tp("--json", "next", flag)
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "--start" in result.error["message"]
    assert _store_bytes(store_root) == before


# --- tp task next --start --brief -------------------------------------------------------------------


def test_next_start_brief_prints_what_brief_prints(tp: Runner, store_root: Path) -> None:
    doc = store_root / "docs" / "spec.md"
    doc.parent.mkdir()
    doc.write_text("# Spec\n\n## Parser\n\nParse every line.\n", encoding="utf-8")
    _add(tp, "Write the parser", "--ref", "docs/spec.md#parser")
    result = tp("--json", "next", "--start", "--brief")
    assert result.code == 0
    assert str(_stored(store_root, "T-0001").status) == "doing"
    brief = tp("--json", "brief", "T-0001")
    assert result.data == brief.data
    assert "Parse every line." in json.dumps(result.data)


def test_next_start_brief_as_text_prints_the_brief(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Write the parser", "--desc", "A long description.")
    result = tp("--no-json", "next", "--start", "--brief")
    assert result.code == 0
    assert result.out == tp("--no-json", "brief", "T-0001").out


# --- what needs git: --branch and the preflight ------------------------------------------------


@pytest.fixture
def repo(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a repository on `main` with the store committed and T-0001 added."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    init_repo(tmp_path)
    assert tp("init").code == 0
    _add(tp, "Parse the Input file!")
    commit_all(tmp_path, "chore: plan")
    return tmp_path


@needs_git
def test_next_start_branch_cuts_the_branch_start_would(tp: Runner, repo: Path) -> None:
    result = tp("--json", "next", "--start", "--branch")
    assert result.code == 0
    assert result.data["id"] == "T-0001"
    assert result.data["status"] == "doing"
    assert result.data["branch_created"] == "task/T-0001-parse-the-input-file"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "task/T-0001-parse-the-input-file"


@needs_git
def test_next_start_branch_refuses_a_dirty_tree_as_start_does(tp: Runner, repo: Path) -> None:
    write_file(repo, "scratch.txt")
    started = tp("--json", "start", "T-0001", "--branch")
    before = _store_bytes(repo)
    result = tp("--json", "next", "--start", "--branch")
    assert result.code == started.code == 1
    assert result.error["code"] == started.error["code"] == "E_PREFLIGHT"
    assert git(repo, "branch", "--list", "task/*") == ""
    assert _store_bytes(repo) == before


@needs_git
def test_next_start_branch_refuses_a_branch_that_exists(tp: Runner, repo: Path) -> None:
    git(repo, "branch", "task/T-0001-parse-the-input-file")
    started = tp("--json", "start", "T-0001", "--branch")
    result = tp("--json", "next", "--start", "--branch")
    assert result.error["code"] == started.error["code"] == "E_CONFLICT"
    assert str(_stored(repo, "T-0001").status) == "todo"


@needs_git
def test_next_start_runs_the_preflight_as_start_does(tp: Runner, repo: Path) -> None:
    _configure(repo, "preflight_on_start = true\n")
    commit_all(repo, "chore: preflight")
    refused = tp("--json", "next", "--start")
    assert refused.error["code"] == tp("--json", "start", "T-0001").error["code"] == "E_PREFLIGHT"
    assert str(_stored(repo, "T-0001").status) == "todo"
    started = tp("--json", "next", "--start", "--branch")
    assert started.code == 0
    names = [check["name"] for check in started.data["preflight"]]
    assert names == ["git-repo", "not-main"]


# --- tp task done and tp task approve name the next task -------------------------------------------------


def _done(tp: Runner, task_id: str, *extra: str) -> dict[str, Any]:
    """Start and close `task_id`; return the close's JSON data."""
    assert tp("start", task_id).code == 0
    result = tp("--json", "done", task_id, *extra)
    assert result.code == 0
    return result.data


def test_done_names_the_task_next_would_print(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "First")
    _add(tp, "Second", "--dep", "T-0001")
    _add(tp, "Third", "--priority", "3")
    data = _done(tp, "T-0001")
    assert data["next"] == {"id": "T-0002", "title": "Second"}
    assert tp("--json", "next").data["id"] == "T-0002"
    assert "waiting" not in data


def test_done_with_nothing_ready_says_what_waits(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "First")
    _add(tp, "Stuck")
    assert tp("block", "T-0002", "--reason", "waiting on the vendor").code == 0
    assert tp("add", "Review", "--kind", "checkpoint", "--dep", "T-0001").code == 0
    data = _done(tp, "T-0001")
    assert data["next"] is None
    assert data["waiting"] == {"blocked": ["T-0002"], "awaiting_approval": ["C-0001"]}


def test_done_of_the_last_task_writes_an_empty_waiting(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "Only")
    data = _done(tp, "T-0001")
    assert data["next"] is None
    assert data["waiting"] == {}


def test_done_on_an_unreconciled_plan_still_closes(tp: Runner, store_root: Path) -> None:
    _add(tp, "Orphan")
    assert tp("add", "Core", "--kind", "milestone").code == 0
    _add(tp, "Child", "--parent", "M-0001")
    assert tp("start", "T-0002").code == 0
    _require_all_parents(store_root)
    result = tp("--json", "done", "T-0002")
    assert result.code == 0
    assert str(_stored(store_root, "T-0002").status) == "done"
    assert result.data["next"] is None
    refused = result.data["waiting"]["refused"]
    assert refused["code"] == "E_UNRECONCILED"
    assert refused["message"]


def test_approve_names_the_task_next_would_print(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    _add(tp, "After the review", "--dep", "C-0001")
    data = tp("--json", "approve", "C-0001").data
    assert data["next"] == {"id": "T-0001", "title": "After the review"}
    assert "waiting" not in data


def test_approve_with_nothing_ready_says_what_waits(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    _add(tp, "In flight")
    assert tp("start", "T-0001").code == 0
    data = tp("--json", "approve", "C-0001").data
    assert data["next"] is None
    assert data["waiting"] == {"doing": ["T-0001"]}


@pytest.mark.parametrize("command", ["done", "approve"])
def test_full_adds_neither_next_nor_waiting(tp: Runner, store_root: Path, command: str) -> None:
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    _add(tp, "Work")
    task_id = "C-0001" if command == "approve" else "T-0001"
    if command == "done":
        assert tp("start", task_id).code == 0
    data = tp("--json", "--full", command, task_id).data
    assert data == task_data(_stored(store_root, task_id))


def test_done_human_output_names_the_next_task(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "First")
    _add(tp, "Second")
    assert tp("start", "T-0001").code == 0
    result = tp("--no-json", "done", "T-0001")
    assert result.code == 0
    lines = result.out.strip().splitlines()
    assert "T-0001" in lines[0]
    assert lines[-1] == "next: T-0002 Second"


def test_done_quiet_output_is_only_the_id(tp: Runner, store_root: Path) -> None:
    del store_root
    _add(tp, "First")
    _add(tp, "Second")
    assert tp("start", "T-0001").code == 0
    result = tp("--quiet", "done", "T-0001")
    assert result.out == "T-0001\n"
