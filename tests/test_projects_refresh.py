"""T-0151: `tp projects refresh` runs the Claude refresh in every registered project.

Each test registers projects under `tmp_path / "repos"` with `tp init --root ... --register`, then
takes the `tp task` deny rules back out of a settings file, so a refresh has something to add.
"""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from taskplan.claude_setup import DENIED
from tests.helpers import Runner

SETTINGS = ".claude/settings.json"
LOCAL = ".claude/settings.local.json"


def _register(tp: Runner, root: Path, name: str, *flags: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    result = tp("--json", "init", "--root", str(root), "--claude", "--register", name, *flags)
    assert result.code == 0, result.err
    return root


def _drop_task_forms(path: Path) -> None:
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["permissions"]["deny"] = [rule for rule in DENIED if "tp task " not in rule]
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def _deny(path: Path) -> set[str]:
    return set(json.loads(path.read_text(encoding="utf-8"))["permissions"]["deny"])


def _by_name(projects: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {project["name"]: project for project in projects}


@pytest.fixture
def repos(tmp_path: Path) -> Path:
    return tmp_path / "repos"


def test_refresh_reports_one_entry_per_project(tp: Runner, repos: Path) -> None:
    stale = _register(tp, repos / "stale", "stale")
    _register(tp, repos / "current", "current")
    gone = _register(tp, repos / "gone", "gone")
    bare = _register(tp, repos / "bare", "bare")
    _drop_task_forms(stale / SETTINGS)
    shutil.rmtree(gone)
    shutil.rmtree(bare / ".plan")
    result = tp("--json", "projects", "refresh")
    assert result.code == 0, result.err
    projects = _by_name(result.data["projects"])
    assert list(projects) == ["bare", "current", "gone", "stale"]
    assert projects["stale"]["outcome"] == "changed"
    assert projects["stale"]["changed"] == [SETTINGS]
    assert projects["current"]["outcome"] == "unchanged"
    assert projects["current"]["changed"] == []
    assert projects["gone"]["outcome"] == "skipped"
    assert "does not exist" in projects["gone"]["reason"]
    assert projects["bare"]["outcome"] == "skipped"
    assert "no .plan/" in projects["bare"]["reason"]
    assert _deny(stale / SETTINGS) == set(DENIED)


def test_refresh_uses_each_projects_saved_choices(tp: Runner, repos: Path) -> None:
    local = _register(tp, repos / "local", "local", "--settings-file", LOCAL)
    _drop_task_forms(local / LOCAL)
    data = tp("--json", "projects", "refresh").data
    assert _by_name(data["projects"])["local"]["changed"] == [LOCAL]
    assert _deny(local / LOCAL) == set(DENIED)
    assert not (local / SETTINGS).exists()


def test_a_failing_project_does_not_stop_the_rest(tp: Runner, repos: Path) -> None:
    broken = _register(tp, repos / "broken", "broken")
    stale = _register(tp, repos / "stale", "stale")
    (broken / SETTINGS).write_text("{not json", encoding="utf-8")
    _drop_task_forms(stale / SETTINGS)
    result = tp("--json", "projects", "refresh")
    assert result.code == 1
    error = result.error
    assert error["code"] == "E_CHECK_FAILED"
    assert "broken" in error["message"]
    assert error["details"]["failed"] == ["broken"]
    projects = _by_name(error["details"]["projects"])
    assert projects["broken"]["outcome"] == "failed"
    assert "not valid JSON" in projects["broken"]["reason"]
    assert projects["stale"]["outcome"] == "changed"
    assert _deny(stale / SETTINGS) == set(DENIED)


def test_a_second_refresh_reports_every_project_unchanged(tp: Runner, repos: Path) -> None:
    for name in ("one", "two"):
        _drop_task_forms(_register(tp, repos / name, name) / SETTINGS)
    tp("--json", "projects", "refresh")
    data = tp("--json", "projects", "refresh").data
    outcomes = {project["outcome"] for project in data["projects"]}
    assert outcomes == {"unchanged"}


def test_group_limits_the_projects_refreshed(tp: Runner, repos: Path) -> None:
    web = _register(tp, repos / "web", "web", "--group", "front")
    api = _register(tp, repos / "api", "api", "--group", "back")
    _drop_task_forms(web / SETTINGS)
    _drop_task_forms(api / SETTINGS)
    data = tp("--json", "projects", "refresh", "--group", "front").data
    assert [project["name"] for project in data["projects"]] == ["web"]
    assert _deny(web / SETTINGS) == set(DENIED)
    assert _deny(api / SETTINGS) != set(DENIED)


def test_the_table_names_each_project_and_its_outcome(tp: Runner, repos: Path) -> None:
    _drop_task_forms(_register(tp, repos / "stale", "stale") / SETTINGS)
    _register(tp, repos / "current", "current")
    result = tp("--no-json", "projects", "refresh")
    assert result.code == 0, result.err
    assert "stale" in result.out
    assert "changed" in result.out
    assert SETTINGS in result.out
    assert "unchanged" in result.out
    assert "Root" in result.out


def test_an_empty_registry_refreshes_nothing(tp: Runner) -> None:
    data = tp("--json", "projects", "refresh").data
    assert data["projects"] == []
