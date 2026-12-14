"""The project registry: where the file is, what it may hold, and `tp projects` / `init --register`.

Every test uses the registry the autouse fixture points `TP_REGISTRY` at, inside `tmp_path`, or
calls the functions with an explicit environment; none touches the host's real registry.
"""

import os
from pathlib import Path

import pytest

from taskplan.errors import ErrorCode, TpError
from taskplan.registry import (
    REGISTRY_ENV_VAR,
    Launch,
    ProjectEntry,
    Registry,
    dump_registry,
    entry_root,
    is_absolute_path,
    load_registry,
    parse_registry,
    registry_path,
    stored_path,
    with_base_env,
)
from tests.helpers import Runner

FILE = Path("projects.toml")


def _registry_file() -> Path:
    """Return the registry the autouse fixture points `TP_REGISTRY` at."""
    return Path(os.environ[REGISTRY_ENV_VAR])


def _make_store(tp: Runner, root: Path) -> Path:
    """Initialise a store at `root` and return it."""
    root.mkdir(parents=True, exist_ok=True)
    assert tp("init", "--root", str(root), "--json").code == 0
    return root


def _error_code(exc: pytest.ExceptionInfo[TpError]) -> ErrorCode:
    """Return the code of a raised `TpError`."""
    return exc.value.code


# Locating the file


def test_tp_registry_names_the_file() -> None:
    path = registry_path({REGISTRY_ENV_VAR: "/x/reg.toml", "APPDATA": "/a"}, Path("/h"), "win32")
    assert path == Path("/x/reg.toml")


def test_windows_uses_appdata() -> None:
    path = registry_path({"APPDATA": "/a"}, Path("/h"), "win32")
    assert path == Path("/a") / "taskplan" / "projects.toml"


def test_elsewhere_uses_xdg_config_home() -> None:
    path = registry_path({"XDG_CONFIG_HOME": "/xdg", "APPDATA": "/a"}, Path("/h"), "darwin")
    assert path == Path("/xdg") / "taskplan" / "projects.toml"


def test_without_variables_it_is_under_the_home_config_dir() -> None:
    path = registry_path({}, Path("/h"), "linux")
    assert path == Path("/h") / ".config" / "taskplan" / "projects.toml"


def test_windows_without_appdata_falls_back_to_home() -> None:
    path = registry_path({}, Path("/h"), "win32")
    assert path == Path("/h") / ".config" / "taskplan" / "projects.toml"


# What the file may hold


def test_a_missing_file_is_an_empty_registry(tmp_path: Path) -> None:
    registry = load_registry(tmp_path / "absent.toml")
    assert registry.projects == {}
    assert registry.version == 1


def test_a_full_file_parses() -> None:
    raw = {
        "version": 1,
        "base_env": "SHARES_ROOT",
        "projects": {"api": {"path": "projects/api", "group": "services"}},
    }
    registry = parse_registry(raw, FILE)
    assert registry.projects["api"] == ProjectEntry(path="projects/api", group="services")


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        ({}, "version must be"),
        ({"version": "1"}, "version must be"),
        ({"version": 2}, "newer than this tp"),
        ({"version": 1, "colour": "red"}, "invalid"),
        ({"version": 1, "projects": {"api": {"path": "/a", "owner": "x"}}}, "invalid"),
        ({"version": 1, "projects": {"Api": {"path": "/a"}}}, "must match"),
        ({"version": 1, "projects": {"api": {"path": "/a", "group": "Svc"}}}, "invalid"),
        ({"version": 1, "projects": {"api": {"path": "C:\\src\\api"}}}, "write paths with /"),
        ({"version": 1, "projects": {"api": {"path": "projects/api"}}}, "sets no base_env"),
    ],
)
def test_a_bad_file_is_refused_saying_why(raw: dict[str, object], fragment: str) -> None:
    with pytest.raises(TpError) as exc:
        parse_registry(raw, FILE)
    assert _error_code(exc) is ErrorCode.E_REGISTRY
    assert fragment in exc.value.message


def test_invalid_toml_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "projects.toml"
    file.write_text("version = = 1\n", encoding="utf-8")
    with pytest.raises(TpError) as exc:
        load_registry(file)
    assert _error_code(exc) is ErrorCode.E_REGISTRY


def test_dump_sorts_projects_and_leaves_out_what_is_unset(tmp_path: Path) -> None:
    registry = Registry(
        version=1,
        projects={"web": ProjectEntry(path="/w"), "api": ProjectEntry(path="/a", group="svc")},
    )
    text = dump_registry(registry)
    assert text.index("[projects.api]") < text.index("[projects.web]")
    assert "base_env" not in text
    assert text.count("group") == 1
    file = tmp_path / "projects.toml"
    file.write_text(text, encoding="utf-8")
    assert load_registry(file) == registry


@pytest.mark.parametrize(
    ("path", "absolute"),
    [("/srv/api", True), ("C:/src/api", True), ("projects/api", False), ("api", False)],
)
def test_absolute_means_absolute_on_either_platform(path: str, *, absolute: bool) -> None:
    assert is_absolute_path(path) is absolute


# Resolving and storing paths


def test_a_relative_path_resolves_against_the_base_variable(tmp_path: Path) -> None:
    registry = Registry(
        version=1, base_env="ROOT", projects={"api": ProjectEntry(path="projects/api")}
    )
    root = entry_root("api", registry, {"ROOT": str(tmp_path)})
    assert root == tmp_path / "projects" / "api"


def test_a_relative_path_with_the_variable_unset_is_a_registry_error() -> None:
    registry = Registry(version=1, base_env="ROOT", projects={"api": ProjectEntry(path="p/api")})
    with pytest.raises(TpError) as exc:
        entry_root("api", registry, {})
    assert _error_code(exc) is ErrorCode.E_REGISTRY
    assert "ROOT" in (exc.value.hint or "")


def test_an_unknown_name_is_not_found() -> None:
    with pytest.raises(TpError) as exc:
        entry_root("nope", Registry(version=1), {})
    assert _error_code(exc) is ErrorCode.E_UNKNOWN_PROJECT
    assert exc.value.exit_code == 4


def test_a_root_under_the_base_is_stored_relative(tmp_path: Path) -> None:
    registry = Registry(version=1, base_env="ROOT")
    stored = stored_path(tmp_path / "projects" / "api", registry, {"ROOT": str(tmp_path)})
    assert stored == "projects/api"


def test_a_root_outside_the_base_is_stored_absolute(tmp_path: Path) -> None:
    registry = Registry(version=1, base_env="ROOT")
    elsewhere = tmp_path / "elsewhere"
    stored = stored_path(elsewhere, registry, {"ROOT": str(tmp_path / "shares")})
    assert stored == elsewhere.resolve().as_posix()


def test_without_a_base_a_root_is_stored_absolute(tmp_path: Path) -> None:
    stored = stored_path(tmp_path / "api", Registry(version=1), {})
    assert stored == (tmp_path / "api").resolve().as_posix()


def test_the_base_cannot_change_under_relative_paths() -> None:
    registry = Registry(version=1, base_env="OLD", projects={"api": ProjectEntry(path="p/api")})
    with pytest.raises(TpError) as exc:
        with_base_env(registry, base_env="NEW")
    assert _error_code(exc) is ErrorCode.E_USAGE
    assert with_base_env(registry, base_env="OLD").base_env == "OLD"


def test_the_base_must_be_a_variable_name() -> None:
    with pytest.raises(TpError) as exc:
        with_base_env(Registry(version=1), base_env="not a name")
    assert _error_code(exc) is ErrorCode.E_USAGE


# tp projects


def test_list_with_no_registry_file_is_empty(tp: Runner) -> None:
    result = tp("projects", "list", "--json")
    assert result.code == 0
    assert result.data["projects"] == []
    assert result.data["registry"] == str(_registry_file())


def test_add_then_list_reports_root_and_store(tp: Runner, tmp_path: Path) -> None:
    root = _make_store(tp, tmp_path / "api")
    added = tp("projects", "add", "api", str(root), "--group", "services", "--json")
    assert added.code == 0, added.err
    assert added.data["project"]["available"] is True
    listed = tp("projects", "list", "--json").data["projects"]
    assert [item["name"] for item in listed] == ["api"]
    assert listed[0]["group"] == "services"
    assert Path(listed[0]["root"]).resolve() == root.resolve()


def test_add_resolves_a_relative_path_against_the_cwd(tp: Runner, tmp_path: Path) -> None:
    _make_store(tp, tmp_path / "api")
    added = tp("projects", "add", "api", "api", "--json")
    assert added.code == 0, added.err
    assert added.data["project"]["path"] == (tmp_path / "api").resolve().as_posix()


def test_add_under_the_base_stores_a_relative_path(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHARES_ROOT_FOR_TEST", str(tmp_path))
    assert tp("projects", "base", "SHARES_ROOT_FOR_TEST", "--json").code == 0
    root = _make_store(tp, tmp_path / "projects" / "api")
    added = tp("projects", "add", "api", str(root), "--json")
    assert added.data["project"]["path"] == "projects/api"
    assert "base_env" in _registry_file().read_text(encoding="utf-8")


def test_add_replaces_an_existing_entry(tp: Runner, tmp_path: Path) -> None:
    tp("projects", "add", "api", str(tmp_path / "one"))
    tp("projects", "add", "api", str(tmp_path / "two"), "--group", "svc")
    listed = tp("projects", "list", "--json").data["projects"]
    assert len(listed) == 1
    assert listed[0]["path"].endswith("/two")
    assert listed[0]["group"] == "svc"


def test_add_refuses_a_bad_name(tp: Runner, tmp_path: Path) -> None:
    result = tp("projects", "add", "My_Api", str(tmp_path), "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert not _registry_file().exists()


def test_rm_removes_and_an_unknown_name_is_not_found(tp: Runner, tmp_path: Path) -> None:
    tp("projects", "add", "api", str(tmp_path))
    assert tp("projects", "rm", "api", "--json").data["removed"] == "api"
    missing = tp("projects", "rm", "api", "--json")
    assert missing.code == 4
    assert missing.error["code"] == "E_UNKNOWN_PROJECT"


def test_list_filters_by_group(tp: Runner, tmp_path: Path) -> None:
    tp("projects", "add", "api", str(tmp_path / "a"), "--group", "services")
    tp("projects", "add", "keys", str(tmp_path / "k"), "--group", "trust")
    tp("projects", "add", "home", str(tmp_path / "h"), "--group", "machine")
    one = tp("projects", "list", "--group", "trust", "--json").data["projects"]
    assert [item["name"] for item in one] == ["keys"]
    two = tp("projects", "list", "--group", "trust,services", "--json").data["projects"]
    assert [item["name"] for item in two] == ["api", "keys"]


def test_check_passes_when_every_entry_holds_a_store(tp: Runner, tmp_path: Path) -> None:
    tp("projects", "add", "api", str(_make_store(tp, tmp_path / "api")))
    result = tp("projects", "check", "--json")
    assert result.code == 0, result.out
    assert result.data["projects"] == 1


def test_check_reports_each_kind_of_problem(tp: Runner, tmp_path: Path) -> None:
    store = _make_store(tp, tmp_path / "api")
    (tmp_path / "bare").mkdir()
    tp("projects", "add", "api", str(store))
    tp("projects", "add", "api-again", str(store))
    tp("projects", "add", "bare", str(tmp_path / "bare"))
    tp("projects", "add", "gone", str(tmp_path / "gone"))
    result = tp("projects", "check", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_CHECK_FAILED"
    found = {(item["code"], item["target"]) for item in result.error["details"]["problems"]}
    assert found == {("same-root", "api-again"), ("no-store", "bare"), ("path-missing", "gone")}


def test_check_portable_reports_absolute_paths(tp: Runner, tmp_path: Path) -> None:
    tp("projects", "add", "api", str(_make_store(tp, tmp_path / "api")))
    assert tp("projects", "check", "--json").code == 0
    result = tp("projects", "check", "--portable", "--json")
    codes = [item["code"] for item in result.error["details"]["problems"]]
    assert codes == ["absolute-path"]


def test_check_reports_an_unset_base_variable(tp: Runner) -> None:
    _registry_file().parent.mkdir(parents=True)
    text = 'version = 1\nbase_env = "UNSET_ROOT_FOR_TEST"\n\n[projects.api]\npath = "p/api"\n'
    _registry_file().write_text(text, encoding="utf-8")
    result = tp("projects", "check", "--json")
    assert result.code == 1
    assert result.error["details"]["problems"][0]["code"] == "unresolved"
    listed = tp("projects", "list", "--json").data["projects"]
    assert listed[0]["root"] is None
    assert "UNSET_ROOT_FOR_TEST" in listed[0]["error"]


def test_a_broken_registry_file_is_a_registry_error(tp: Runner) -> None:
    _registry_file().parent.mkdir(parents=True)
    _registry_file().write_text("version = 9\n", encoding="utf-8")
    result = tp("projects", "list", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_REGISTRY"


# tp init --register


def test_init_register_adds_the_new_root(tp: Runner, tmp_path: Path) -> None:
    root = tmp_path / "api"
    root.mkdir()
    result = tp("init", "--root", str(root), "--register", "api", "--group", "svc", "--json")
    assert result.code == 0, result.err
    assert result.data["registered"]["name"] == "api"
    entry = load_registry(_registry_file()).projects["api"]
    assert entry == ProjectEntry(path=root.resolve().as_posix(), group="svc")


def test_init_group_needs_register(tp: Runner) -> None:
    result = tp("init", "--group", "svc", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert not Path(".plan").exists()


# The launch table


def test_launch_table_parses() -> None:
    raw = {"version": 1, "launch": {"terminal": ["wezterm", "start", "--cwd", "{cwd}", "--"]}}
    registry = parse_registry(raw, FILE)
    assert registry.launch == Launch(terminal=["wezterm", "start", "--cwd", "{cwd}", "--"])
    assert registry.launch.browser is None


@pytest.mark.parametrize(
    "launch",
    [{"terminal": []}, {"browser": []}, {"editor": ["vim"]}],
    ids=["empty-terminal", "empty-browser", "unknown-key"],
)
def test_a_bad_launch_table_is_refused(launch: dict[str, object]) -> None:
    with pytest.raises(TpError) as exc:
        parse_registry({"version": 1, "launch": launch}, FILE)
    assert _error_code(exc) is ErrorCode.E_REGISTRY


def test_projects_add_keeps_launch(tp: Runner, tmp_path: Path) -> None:
    file = _registry_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text('version = 1\n\n[launch]\nbrowser = ["firefox"]\n', encoding="utf-8")
    root = _make_store(tp, tmp_path / "api")
    assert tp("projects", "add", "api", str(root), "--json").code == 0
    registry = load_registry(file)
    assert registry.launch == Launch(browser=["firefox"])
    assert "api" in registry.projects
