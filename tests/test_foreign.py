"""Writes into another project: its rules govern, verify runs there, git is checked, origin is kept.

Each test has the current directory's store, `home`, and a registered project `api` (id prefix B)
beside it. A command reaching `api` by `--project` or a qualified id is foreign; the same command
run against `home` is the control.
"""

import json
import sys
import tomllib
from pathlib import Path

import pytest
import tomli_w

from taskplan.foreign import aimed_elsewhere, ignored_variables
from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git, write
from tests.helpers import OK_CMD, Runner

# Passes only in a directory holding `api-marker`, which only the api project has.
IN_API_CMD = "import pathlib, sys; sys.exit(0 if pathlib.Path('api-marker').exists() else 1)"


def _api_root(tmp_path: Path) -> Path:
    """Return where the api project lives."""
    return tmp_path / "elsewhere" / "api"


def _events(root: Path) -> list[dict[str, object]]:
    """Return the events of the store at `root`."""
    text = (root / ".plan" / "events.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def _set_verify_shell(root: Path) -> None:
    """Make the store at `root` run verify commands with this Python, as the `tp` fixture's env does."""
    config = root / ".plan" / "config.toml"
    values = tomllib.loads(config.read_text(encoding="utf-8"))
    values["verify_shell"] = sys.executable
    config.write_text(tomli_w.dumps(values), encoding="utf-8")


@pytest.fixture
def api(tp: Runner, tmp_path: Path) -> Path:
    """Return a registered project `api` with id prefix B, beside a registered store `home`."""
    assert tp("init", "--register", "home", "--json").code == 0
    root = _api_root(tmp_path)
    root.mkdir(parents=True)
    result = tp("init", "--root", str(root), "--prefix", "B", "--register", "api", "--json")
    assert result.code == 0, result.err
    _set_verify_shell(root)
    return root


@pytest.fixture
def api_repo(api: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Return the api project as a clean git repository on main, its store committed."""
    hide_git_config(monkeypatch, tmp_path)
    init_repo(api)
    commit_all(api, "chore: add the plan")
    return api


# Telling a foreign command apart


def test_aimed_elsewhere(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".plan").mkdir(parents=True)
    other = tmp_path / "other"
    assert aimed_elsewhere(None, home) is False
    assert aimed_elsewhere(home, home / "sub") is False
    assert aimed_elsewhere(other, home) is True
    assert aimed_elsewhere(home, tmp_path / "nowhere") is True


def test_ignored_variables_keeps_the_run_variables() -> None:
    environ = {"TP_REQUIRE_VERIFY": "0", "TP_JSON": "1", "tp_actor": "x", "TP_REGISTRY": "r"}
    assert ignored_variables(environ) == ["TP_REQUIRE_VERIFY"]


# The target's rules govern


def test_a_variable_cannot_loosen_the_targets_rules(
    tp: Runner, api: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del api
    monkeypatch.setenv("TP_REQUIRE_VERIFY", "false")
    tp("add", "Home task")
    assert tp("start", "T-0001").code == 0
    assert tp("done", "T-0001", "--json").code == 0
    tp("--project", "api", "add", "Remote task")
    assert tp("start", "api:B-0001").code == 0
    refused = tp("done", "api:B-0001", "--json")
    assert refused.code == 1
    assert refused.error["code"] == "E_NO_VERIFY"


def test_the_actor_variable_is_still_read(
    tp: Runner, api: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_ACTOR", "reviewer")
    tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    assert _events(api)[-1]["actor"] == "reviewer"


def test_verify_runs_in_the_targets_root(tp: Runner, api: Path) -> None:
    write(api, "api-marker")
    tp("--project", "api", "add", "Remote task", "--verify", IN_API_CMD)
    tp("start", "api:B-0001")
    done = tp("done", "api:B-0001", "--json")
    assert done.code == 0, done.out
    tp("add", "Home task", "--verify", IN_API_CMD)
    tp("start", "T-0001")
    assert tp("done", "T-0001", "--json").code == 2


# What a foreign command reports and records


def test_the_envelope_names_the_target_only_when_foreign(tp: Runner, api: Path) -> None:
    foreign = tp("--project", "api", "list", "--json").json()
    assert foreign["target"]["project"] == "api"
    assert Path(foreign["target"]["root"]).resolve() == api.resolve()
    assert "target" not in tp("list", "--json").json()


def test_events_record_the_origin_of_a_foreign_write(tp: Runner, api: Path) -> None:
    tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    tp("note", "api:B-0001", "from home")
    tp("add", "Home task", "--verify", OK_CMD)
    assert [event["origin"] for event in _events(api)] == ["home", "home"]
    assert all("origin" not in event for event in _events(Path.cwd()))


def test_an_unregistered_caller_is_recorded_as_such(
    tp: Runner, api: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path_factory.mktemp("outside-any-store"))
    tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    assert _events(api)[-1]["origin"] == "unregistered"


# The target's git state


@needs_git
def test_a_target_mid_merge_is_refused_but_still_readable(tp: Runner, api_repo: Path) -> None:
    head = git(api_repo, "rev-parse", "HEAD")
    write(api_repo, ".git/MERGE_HEAD", f"{head}\n")
    refused = tp("--project", "api", "add", "Remote task", "--verify", OK_CMD, "--json")
    assert refused.code == 1
    assert refused.error["code"] == "E_GIT"
    assert "merge" in refused.error["message"]
    assert tp("--project", "api", "list", "--json").code == 0


@needs_git
def test_a_target_on_main_with_changes_is_written_with_warnings(tp: Runner, api_repo: Path) -> None:
    write(api_repo, "src/change.py")
    added = tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    assert added.code == 0, added.err
    assert "is on main" in added.err
    assert "1 changed file(s) outside .plan/" in added.err
    assert "left uncommitted there" in added.err


@needs_git
def test_a_target_on_a_clean_branch_warns_only_that_it_is_uncommitted(
    tp: Runner, api_repo: Path
) -> None:
    git(api_repo, "switch", "-q", "-c", "feat/x")
    added = tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    assert added.code == 0, added.err
    assert "is on main" not in added.err
    assert "changed file(s)" not in added.err
    assert "left uncommitted there" in added.err


def test_a_target_outside_git_is_written_with_a_warning(tp: Runner, api: Path) -> None:
    del api
    added = tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    assert added.code == 0, added.err
    assert "not in a git repository" in added.err


def test_a_command_on_the_home_store_is_not_guarded(tp: Runner, api: Path) -> None:
    del api
    added = tp("task", "add", "Home task", "--verify", OK_CMD)
    assert added.code == 0
    assert added.err == ""
