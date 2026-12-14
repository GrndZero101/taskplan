"""Waiting on another project: `waits_on` read from the other project's committed `main_ref`.

The end-to-end tests have the current directory's store, `home`, and a registered project `api`
(id prefix B) in its own git repository on `main`. A wait is satisfied only by what `api` has
committed on `main`, so each test commits there, or deliberately does not.
"""

import json
import sys
import tomllib
from pathlib import Path

import pytest
import tomli_w

from taskplan.hooks import session_brief
from taskplan.models import Status, Task
from taskplan.remote import Committed, Unavailable
from taskplan.store import Store
from taskplan.waits import WaitReader
from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git
from tests.helpers import OK_CMD, Runner


def _set(root: Path, key: str, value: object) -> None:
    """Set `key` in the store's config file at `root`."""
    config = root / ".plan" / "config.toml"
    values = tomllib.loads(config.read_text(encoding="utf-8"))
    values[key] = value
    config.write_text(tomli_w.dumps(values), encoding="utf-8")


def _force_waits(root: Path, task_id: str, waits: list[str]) -> None:
    """Give a task `waits` through the store directly, past the checks `tp` would make."""
    store = Store.at(root)
    with store.transaction("tester") as tx:
        task = tx.get(task_id)
        tx.replace(task.updated({"waits_on": waits}), "edit")


@pytest.fixture
def api(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return project `api` in a git repository on main, with B-0001 committed as todo."""
    hide_git_config(monkeypatch, tmp_path)
    assert tp("init", "--register", "home").code == 0
    root = tmp_path / "elsewhere" / "api"
    root.mkdir(parents=True)
    init_repo(root)
    assert tp("init", "--root", str(root), "--prefix", "B", "--register", "api").code == 0
    _set(root, "verify_shell", sys.executable)
    assert tp("--project", "api", "add", "Token endpoint", "--verify", OK_CMD).code == 0
    commit_all(root, "chore: plan")
    return root


def _close_in_api(tp: Runner) -> None:
    """Start and finish B-0001 in the api project's working tree."""
    assert tp("start", "api:B-0001").code == 0
    assert tp("done", "api:B-0001").code == 0


# Resolving entries


class _FakeRead:
    """Serves projects from a dict in place of git, recording each name read."""

    def __init__(self, projects: dict[str, Committed | Unavailable]) -> None:
        """Serve `projects`."""
        self.projects = projects
        self.calls: list[str] = []

    def __call__(self, name: str) -> Committed | Unavailable:
        """Return project `name`, recording the read."""
        self.calls.append(name)
        return self.projects[name]


def test_states_and_one_read_per_project(tmp_path: Path) -> None:
    statuses = {"B-0001": Status.done, "B-0002": Status.doing}
    projects: dict[str, Committed | Unavailable] = {
        "api": Committed("api", tmp_path, "main", "public", statuses),
        "gone": Unavailable("gone", "no such path"),
    }
    fake = _FakeRead(projects)
    reader = WaitReader(fake)
    assert reader.state_of("api:B-0001").state == "done"
    opened = reader.state_of("api:B-0002")
    assert (opened.state, opened.status) == ("open", "doing")
    assert reader.state_of("api:B-0009").state == "missing"
    assert reader.state_of("gone:T-0001").describe() == "gone:T-0001 (unavailable: no such path)"
    assert fake.calls == ["api", "gone"]


def test_the_brief_counts_a_held_task_as_not_ready() -> None:
    stamp = "2026-11-27T00:00:00Z"
    task = Task.model_validate({
        "id": "T-0001",
        "title": "Use the token",
        "created_at": stamp,
        "updated_at": stamp,
        "waits_on": ["api:B-0001"],
    })
    tasks = {task.id: task}
    assert "ready: 1" in session_brief(tasks)
    assert "ready: 0" in session_brief(tasks, waiting={"T-0001": ["api:B-0001 (open: todo)"]})


# Readiness follows the other project's main


@needs_git
def test_a_wait_holds_a_task_until_done_is_committed_on_main(tp: Runner, api: Path) -> None:
    added = tp(
        "add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD, "--json", "--full"
    )
    assert added.code == 0, added.err
    assert added.data["waits_on"] == ["api:B-0001"]
    empty = tp("next", "--json")
    assert empty.code == 3
    assert empty.error["details"]["waiting_on_projects"] == {"T-0001": ["api:B-0001 (open: todo)"]}
    status = tp("status", "--json").data
    assert status["waiting_on_projects"] == {"T-0001": ["api:B-0001 (open: todo)"]}
    _close_in_api(tp)
    assert tp("next", "--json").code == 3, "done but not committed must not release"
    commit_all(api, "chore: close B-0001")
    assert tp("next", "--json").data["id"] == "T-0001"
    assert tp("status", "--json").data["waiting_on_projects"] == {}


@needs_git
def test_done_on_a_branch_releases_no_one_until_merged(tp: Runner, api: Path) -> None:
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    git(api, "switch", "-q", "-c", "feat/token")
    _close_in_api(tp)
    commit_all(api, "feat: token endpoint")
    assert tp("list", "--ready", "--json").data == []
    git(api, "switch", "-q", "main")
    git(api, "merge", "-q", "--no-ff", "-m", "feat: token endpoint", "feat/token")
    assert [task["id"] for task in tp("list", "--ready", "--json").data] == ["T-0001"]


@needs_git
def test_cancelled_does_not_release_a_wait(tp: Runner, api: Path) -> None:
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    assert tp("cancel", "api:B-0001", "--reason", "dropped").code == 0
    commit_all(api, "chore: drop B-0001")
    shown = tp("show", "T-0001", "--json").data
    assert shown["ready"] is False
    assert shown["waits"][0]["state"] == "open"
    assert shown["waits"][0]["status"] == "cancelled"


@needs_git
def test_start_and_done_are_refused_while_waiting(tp: Runner, api: Path) -> None:
    del api
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    refused = tp("start", "T-0001", "--json")
    assert refused.code == 1
    assert refused.error["code"] == "E_DEPS_NOT_DONE"
    assert refused.error["details"]["pending"][0]["entry"] == "api:B-0001"
    assert tp("start", "T-0001", "--force", "--json").code == 0
    assert tp("done", "T-0001", "--json").error["code"] == "E_DEPS_NOT_DONE"


@needs_git
def test_approve_is_refused_while_a_checkpoint_waits(
    tp: Runner, api: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del api
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    assert tp("add", "Review", "--kind", "checkpoint", "--wait", "api:B-0001").code == 0
    refused = tp("approve", "C-0001", "--json")
    assert refused.code == 1
    assert refused.error["code"] == "E_DEPS_NOT_DONE"
    assert "`tp task edit C-0001 --rm-wait api:B-0001`" in refused.error["details"]["hint"]
    assert tp("edit", "C-0001", "--rm-wait", "api:B-0001").code == 0
    assert tp("approve", "C-0001", "--json").data["status"] == "done"


@needs_git
def test_approve_is_refused_over_a_wait_on_an_unregistered_project(
    tp: Runner, api: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del api
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    assert tp("add", "Review", "--kind", "checkpoint").code == 0
    _force_waits(Path.cwd(), "C-0001", ["ghost:T-0009"])
    refused = tp("approve", "C-0001", "--json")
    assert refused.error["code"] == "E_DEPS_NOT_DONE"
    assert refused.error["details"]["pending"][0]["state"] == "unavailable"
    assert "`tp task edit C-0001 --rm-wait ghost:T-0009`" in refused.error["details"]["hint"]


@needs_git
def test_the_board_lists_waits_on_other_projects(tp: Runner, api: Path) -> None:
    del api
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    board = tp("export", "board", "--no-timestamp").out
    assert "## Waiting on other projects" in board
    assert "- T-0001: api:B-0001 (open: todo)" in board


# Storing a wait


@needs_git
def test_a_wait_registers_the_store_feature(tp: Runner, api: Path) -> None:
    del api
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    config = tomllib.loads((Path.cwd() / ".plan" / "config.toml").read_text(encoding="utf-8"))
    assert config["features"] == ["status-since", "waits-on"]
    assert tp("edit", "T-0001", "--rm-wait", "api:B-0001").code == 0
    config = tomllib.loads((Path.cwd() / ".plan" / "config.toml").read_text(encoding="utf-8"))
    assert config["features"] == ["status-since"]
    edited = tp("edit", "T-0001", "--add-wait", "api:B-0001", "--json", "--full").data
    assert edited["waits_on"] == ["api:B-0001"]


@needs_git
@pytest.mark.parametrize(
    ("entry", "code"),
    [
        ("api:B-0099", "E_NOT_FOUND"),
        ("home:T-0001", "E_USAGE"),
        ("B-0001", "E_USAGE"),
        ("nope:T-0001", "E_VISIBILITY"),
    ],
)
def test_a_bad_wait_is_refused(tp: Runner, api: Path, entry: str, code: str) -> None:
    del api
    tp("add", "Something", "--verify", OK_CMD)
    result = tp("add", "Use the token", "--wait", entry, "--json")
    assert result.error["code"] == code
    assert len(tp("list", "--json").data) == 1


@needs_git
def test_a_public_store_cannot_wait_on_a_private_project(tp: Runner, api: Path) -> None:
    _set(api, "visibility", "private")
    commit_all(api, "chore: private")
    refused = tp("add", "Use the token", "--wait", "api:B-0001", "--json")
    assert refused.error["code"] == "E_VISIBILITY"
    _set(Path.cwd(), "visibility", "private")
    assert tp("add", "Use the token", "--wait", "api:B-0001", "--json").code == 0


@needs_git
def test_a_private_store_may_wait_on_an_unavailable_project(tp: Runner, api: Path) -> None:
    del api
    _set(Path.cwd(), "visibility", "private")
    tp("projects", "add", "gone", str(Path.cwd() / "gone"))
    added = tp("add", "Later", "--wait", "gone:T-0001", "--json")
    assert added.code == 0, added.err
    assert "cannot be read on this host" in added.err
    checked = tp("check", "--json")
    assert checked.code == 0, checked.out
    assert checked.data["warnings"][0]["code"] == "waits-on-unavailable"


# tp store check


@needs_git
def test_check_reports_a_missing_or_self_wait(tp: Runner, api: Path) -> None:
    del api
    tp("add", "One", "--verify", OK_CMD)
    tp("add", "Two", "--verify", OK_CMD)
    _force_waits(Path.cwd(), "T-0001", ["api:B-0099"])
    _force_waits(Path.cwd(), "T-0002", ["home:T-0001"])
    result = tp("check", "--json")
    assert result.code == 1
    found = {(item["code"], item["target"]) for item in result.error["details"]["problems"]}
    assert found == {("waits-on-missing", "T-0001"), ("waits-on-self", "T-0002")}


@needs_git
def test_check_reports_a_public_store_naming_a_private_project(tp: Runner, api: Path) -> None:
    tp("add", "One", "--wait", "api:B-0001", "--verify", OK_CMD)
    _set(api, "visibility", "private")
    commit_all(api, "chore: private")
    result = tp("check", "--json")
    codes = [item["code"] for item in result.error["details"]["problems"]]
    assert codes == ["waits-on-visibility"]


@needs_git
def test_events_of_a_wait_are_plain_json(tp: Runner, api: Path) -> None:
    del api
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    lines = (Path.cwd() / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["waits_on"] == ["api:B-0001"]


# What Claude is told


def _waiting_task(number: int) -> Task:
    """Return a todo task T-000N waiting on api:B-000N."""
    stamp = "2026-11-27T00:00:00Z"
    return Task.model_validate({
        "id": f"T-000{number}",
        "title": f"Task {number}",
        "created_at": stamp,
        "updated_at": stamp,
        "waits_on": [f"api:B-000{number}"],
    })


def test_the_brief_lists_at_most_three_waiting_tasks() -> None:
    made = [_waiting_task(number) for number in range(1, 6)]
    tasks = {task.id: task for task in made}
    waiting = {task_id: [f"api:B-000{task_id[-1]} (open: todo)"] for task_id in tasks}
    brief = session_brief(tasks, waiting=waiting)
    assert "### Waiting on other projects" in brief
    assert "- T-0001: api:B-0001 (open: todo)" in brief
    assert "- T-0004:" not in brief
    assert "- and 2 more: `tp status`" in brief


@needs_git
def test_the_session_start_hook_names_the_wait(tp: Runner, api: Path) -> None:
    del api
    tp("add", "Use the token", "--wait", "api:B-0001", "--verify", OK_CMD)
    brief = tp("hook", "session-start").out
    assert "ready: 0" in brief
    assert "- T-0001: api:B-0001 (open: todo)" in brief
