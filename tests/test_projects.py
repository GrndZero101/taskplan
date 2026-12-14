"""Addressing another project: `--project`, `TP_PROJECT` and qualified ids such as `api:B-0001`.

Each test has two stores: `home`, the current directory's, and `api`, registered under that name
with its own id prefix `B`. An id or a setting from `api` proves the command used `api`'s store
and `.plan/config.toml`, not the current directory's.
"""

import os
from pathlib import Path

import pytest

from taskplan.errors import ErrorCode, TpError
from taskplan.projects import project_name_for, settings_root, split_qualified
from taskplan.registry import REGISTRY_ENV_VAR, ProjectEntry, Registry, load_registry
from tests.helpers import OK_CMD, Runner


@pytest.fixture
def api_root(tp: Runner, tmp_path: Path) -> Path:
    """Return a registered project `api` with id prefix B, beside a store in the cwd."""
    assert tp("init", "--json").code == 0
    root = tmp_path / "elsewhere" / "api"
    root.mkdir(parents=True)
    result = tp("init", "--root", str(root), "--prefix", "B", "--register", "api", "--json")
    assert result.code == 0, result.err
    return root


def _ids(result_data: list[dict[str, object]]) -> list[object]:
    """Return the ids in a `tp task list --json` result."""
    return [item["id"] for item in result_data]


# Parsing and resolving


@pytest.mark.parametrize(
    ("value", "project", "bare"),
    [
        ("api:T-0012", "api", "T-0012"),
        ("my-app:D-0001", "my-app", "D-0001"),
        ("T-0012", None, "T-0012"),
        ("Api:T-0012", None, "Api:T-0012"),
        ("api:t-0012", None, "api:t-0012"),
        ("api:T-0012:x", None, "api:T-0012:x"),
    ],
)
def test_split_qualified(value: str, project: str | None, bare: str) -> None:
    qualified = split_qualified(value)
    assert qualified.project == project
    assert qualified.id == bare


def test_root_and_project_together_are_refused(tmp_path: Path) -> None:
    with pytest.raises(TpError) as exc:
        settings_root(tmp_path, "api")
    assert exc.value.code is ErrorCode.E_USAGE


def test_project_name_for_finds_the_entry_naming_a_root(tmp_path: Path) -> None:
    registry = Registry(
        version=1,
        base_env="ROOT",
        projects={
            "api": ProjectEntry(path=(tmp_path / "api").as_posix()),
            "web": ProjectEntry(path="web"),
        },
    )
    assert project_name_for(tmp_path / "api", registry, {}) == "api"
    assert project_name_for(tmp_path / "web", registry, {}) is None
    assert project_name_for(tmp_path / "web", registry, {"ROOT": str(tmp_path)}) == "web"
    assert project_name_for(tmp_path / "other", registry, {"ROOT": str(tmp_path)}) is None


# --project and TP_PROJECT


def test_project_flag_aims_a_command_at_that_store(tp: Runner, api_root: Path) -> None:
    added = tp("--project", "api", "add", "Remote task", "--verify", OK_CMD, "--json")
    assert added.code == 0, added.err
    assert added.data["id"] == "B-0001"
    assert _ids(tp("list", "--json").data) == []
    assert _ids(tp("list", "--project", "api", "--json").data) == ["B-0001"]
    assert (api_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").count("B-0001") == 1


def test_tp_project_variable_works_like_the_flag(
    tp: Runner, api_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del api_root
    monkeypatch.setenv("TP_PROJECT", "api")
    assert tp("add", "Remote", "--verify", OK_CMD, "--json").data["id"] == "B-0001"


def test_an_unknown_project_is_not_found(tp: Runner, api_root: Path) -> None:
    del api_root
    result = tp("--project", "nope", "list", "--json")
    assert result.code == 4
    assert result.error["code"] == "E_UNKNOWN_PROJECT"


def test_a_project_with_no_store_is_unavailable(tp: Runner, api_root: Path, tmp_path: Path) -> None:
    del api_root
    (tmp_path / "bare").mkdir()
    tp("projects", "add", "bare", str(tmp_path / "bare"))
    result = tp("--project", "bare", "list", "--json")
    assert result.code == 4
    assert result.error["code"] == "E_PROJECT_UNAVAILABLE"


def test_project_and_root_together_are_a_usage_error(tp: Runner, api_root: Path) -> None:
    result = tp("--project", "api", "--root", str(api_root), "list", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_init_with_project_creates_the_store_at_its_registered_root(
    tp: Runner, tmp_path: Path
) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    tp("projects", "add", "fresh", str(root))
    assert tp("init", "--project", "fresh", "--json").code == 0
    assert (root / ".plan").is_dir()
    assert not (tmp_path / ".plan").exists()


# Qualified ids


def test_a_qualified_id_reaches_the_other_store(tp: Runner, api_root: Path) -> None:
    assert tp("add", "Home task", "--verify", OK_CMD).code == 0
    tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    shown = tp("show", "api:B-0001", "--json")
    assert shown.code == 0, shown.err
    assert shown.data["title"] == "Remote task"
    assert tp("note", "api:B-0001", "checked from home", "--json").code == 0
    assert tp("start", "api:B-0001", "--json").data["status"] == "doing"
    assert "checked from home" in (api_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8")
    assert tp("show", "T-0001", "--json").data["status"] == "todo"


def test_a_qualified_doc_id_reaches_the_other_store(tp: Runner, api_root: Path) -> None:
    del api_root
    created = tp("--project", "api", "doc", "new", "Remote spec", "--kind", "spec", "--json")
    assert created.code == 0, created.err
    shown = tp("doc", "show", f"api:{created.data['id']}", "--json")
    assert shown.code == 0, shown.err
    assert shown.data["title"] == "Remote spec"


def test_note_text_that_looks_qualified_is_left_alone(tp: Runner, api_root: Path) -> None:
    del api_root
    tp("add", "Home task", "--verify", OK_CMD)
    assert tp("note", "T-0001", "api:B-0001", "--json").code == 0
    notes = tp("show", "T-0001", "--json").data["notes"]
    assert notes[-1]["text"] == "api:B-0001"


def test_a_qualified_id_naming_another_project_than_the_flag_is_refused(
    tp: Runner, api_root: Path, tmp_path: Path
) -> None:
    del api_root
    other = tmp_path / "web"
    other.mkdir()
    tp("init", "--root", str(other), "--register", "web")
    result = tp("--project", "web", "show", "api:B-0001", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_a_qualified_id_agrees_with_root_naming_the_same_store(tp: Runner, api_root: Path) -> None:
    tp("--project", "api", "add", "Remote task", "--verify", OK_CMD)
    same = tp("--root", str(api_root), "show", "api:B-0001", "--json")
    assert same.code == 0, same.err
    elsewhere = tp("--root", str(Path.cwd()), "show", "api:B-0001", "--json")
    assert elsewhere.code == 1
    assert elsewhere.error["code"] == "E_USAGE"


def test_the_registry_holds_the_registered_root(api_root: Path) -> None:
    registry = load_registry(Path(os.environ[REGISTRY_ENV_VAR]))
    assert project_name_for(api_root, registry) == "api"


def test_focus_accepts_qualified_ids(tp: Runner, api_root: Path) -> None:
    added = tp("--project", "api", "add", "Stage", "--kind", "milestone", "--json")
    milestone = added.data["id"]
    focused = tp("focus", f"api:{milestone}", "--json")
    assert focused.code == 0, focused.err
    assert '"focus":true' in (api_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8")
    assert tp("unfocus", f"api:{milestone}", "--json").code == 0
    assert '"focus":true' not in (api_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8")


def test_focus_refuses_two_projects(tp: Runner, api_root: Path, tmp_path: Path) -> None:
    del api_root
    other = tmp_path / "elsewhere" / "web"
    other.mkdir(parents=True)
    assert tp("init", "--root", str(other), "--register", "web", "--json").code == 0
    refused = tp("focus", "api:M-0001", "web:M-0001", "--json")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"
    assert "one project at a time" in refused.error["message"]
