"""Settings precedence: flag, then environment variable, then `.plan/config.toml`, then default.

The last section checks the wiring. A run setting takes four coordinated edits — `Settings`,
`_Overrides`, a `GlobalOptions` field and an option in `options.py` — and a missed one fails
silently: the flag is accepted and ignored, or the variable is read but never documented. These
tests name whichever edit is missing. Project settings (`PROJECT_FIELDS`) take no flag.
"""

import dataclasses
import functools
from pathlib import Path
from typing import Any

import pytest
import typer

from taskplan import config
from taskplan.cli import app
from taskplan.config import (
    ENV_PREFIX,
    FILE_ONLY_FIELDS,
    PROJECT_FIELDS,
    GlobalOptions,
    Icons,
    Settings,
    SettingsError,
    env_var,
    load_settings,
    secret_fields,
)
from taskplan.config_file import ConfigFileError, config_path, find_config, read_config_file
from tests.helpers import Runner

JSON_VAR = env_var("json_mode")
VERBOSE_VAR = env_var("verbose")


def _write_config(root: Path, text: str) -> Path:
    """Create `.plan/config.toml` under `root` with `text`."""
    path = root / ".plan" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_apply_when_nothing_is_set() -> None:
    settings = load_settings(GlobalOptions())
    assert settings.json_mode is False
    assert settings.actor == "agent"
    assert settings.verify_timeout == 600


def test_json_mode_reads_tp_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_JSON", "1")
    assert JSON_VAR == "TP_JSON"
    assert load_settings(GlobalOptions()).json_mode is True


def test_flag_overrides_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_JSON", "1")
    assert load_settings(GlobalOptions(json_mode=False)).json_mode is False


def test_absent_flag_does_not_mask_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VERBOSE_VAR, "1")
    assert load_settings(GlobalOptions(verbose=None)).verbose is True


def test_config_file_is_found_by_walking_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(tmp_path, 'prefix = "TASK"\nverify_timeout = 30\n')
    nested = tmp_path / "src" / "deep"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    settings = load_settings(GlobalOptions())
    assert settings.prefix == "TASK"
    assert settings.verify_timeout == 30


def test_environment_overrides_the_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(tmp_path, "max_stop_blocks = 2\n")
    monkeypatch.setenv("TP_MAX_STOP_BLOCKS", "9")
    assert load_settings(GlobalOptions()).max_stop_blocks == 9


def test_root_flag_selects_the_config_file(tmp_path: Path) -> None:
    other = tmp_path / "other"
    _write_config(other, 'actor = "ci"\n')
    assert load_settings(GlobalOptions(root=other)).actor == "ci"


def test_a_run_setting_in_the_config_file_is_rejected(tmp_path: Path) -> None:
    _write_config(tmp_path, "verbose = true\n")
    with pytest.raises(SettingsError, match="not a project setting"):
        load_settings(GlobalOptions())


def test_invalid_toml_names_the_file(tmp_path: Path) -> None:
    path = _write_config(tmp_path, "prefix = \n")
    with pytest.raises(ConfigFileError, match="not valid TOML"):
        read_config_file(path, PROJECT_FIELDS)


def test_invalid_value_names_the_setting_and_where_to_fix_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TP_PREFIX", "lower")
    with pytest.raises(SettingsError, match=r"TP_PREFIX or \.plan/config\.toml"):
        load_settings(GlobalOptions())


def test_invalid_flag_setting_names_its_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_JSON", "maybe")
    with pytest.raises(SettingsError, match="--json or TP_JSON"):
        load_settings(GlobalOptions())


def test_config_path_prefers_the_given_root(tmp_path: Path) -> None:
    assert config_path(tmp_path, Path("/elsewhere")) == tmp_path / ".plan" / "config.toml"
    assert find_config(tmp_path) is None


def test_icons_default_to_unicode_and_follow_flag_then_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert load_settings(GlobalOptions()).icons == "unicode"
    monkeypatch.setenv("TP_ICONS", "nerd")
    assert load_settings(GlobalOptions()).icons == "nerd"
    assert load_settings(GlobalOptions(icons=Icons.ascii)).icons == "ascii"


def test_unknown_icons_name_the_choices(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_ICONS", "emoji")
    with pytest.raises(SettingsError, match=r"unicode.*nerd.*ascii"):
        load_settings(GlobalOptions())


def test_icons_are_read_when_aimed_at_another_project(monkeypatch: pytest.MonkeyPatch) -> None:
    # They describe the terminal, not the project, so the caller's choice still holds.
    monkeypatch.setenv("TP_ICONS", "nerd")
    assert load_settings(GlobalOptions(), foreign=True).icons == "nerd"


def test_tree_lines_default_off_and_follow_flag_then_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert load_settings(GlobalOptions()).tree_lines is False
    monkeypatch.setenv("TP_TREE_LINES", "1")
    assert load_settings(GlobalOptions()).tree_lines is True
    assert load_settings(GlobalOptions(tree_lines=False)).tree_lines is False
    assert load_settings(GlobalOptions(), foreign=True).tree_lines is True


def test_unrelated_prefixed_variable_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(f"{ENV_PREFIX}NOT_A_SETTING", "x")
    assert load_settings(GlobalOptions()) == Settings()


# One string, one boolean and one path setting, plus `project`, whose empty value used to clash
# with `--root`.
EMPTY_IS_UNSET = [
    ("actor", "agent"),
    ("verbose", False),
    ("root", None),
    ("project", None),
]


@pytest.mark.parametrize("foreign", [False, True])
@pytest.mark.parametrize(("field", "default"), EMPTY_IS_UNSET)
def test_an_empty_variable_is_unset(
    monkeypatch: pytest.MonkeyPatch, field: str, default: object, *, foreign: bool
) -> None:
    monkeypatch.setenv(env_var(field), "")
    settings = load_settings(GlobalOptions(), foreign=foreign)
    assert settings.model_dump()[field] == default


def test_an_empty_variable_does_not_mask_the_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(tmp_path, 'prefix = "TASK"\n')
    monkeypatch.setenv("TP_PREFIX", "")
    assert load_settings(GlobalOptions()).prefix == "TASK"


@pytest.mark.parametrize("foreign", [False, True])
def test_a_non_empty_variable_is_still_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, foreign: bool
) -> None:
    monkeypatch.setenv("TP_ACTOR", "ci")
    monkeypatch.setenv("TP_VERBOSE", "1")
    monkeypatch.setenv("TP_ROOT", str(tmp_path / "other"))
    settings = load_settings(GlobalOptions(), foreign=foreign)
    assert (settings.actor, settings.verbose, settings.root) == ("ci", True, tmp_path / "other")


@pytest.mark.parametrize("variable", ["TP_PROJECT", "TP_ROOT"])
def test_an_empty_target_variable_leaves_root_to_the_flag(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    assert tp("--root", str(other), "init").code == 0
    monkeypatch.setenv(variable, "")
    result = tp("--json", "--root", str(other), "status")
    assert result.code == 0, result.out
    assert result.json()["target"]["root"] == str(other)


# --- wiring: every setting reaches every place it must ------------------------------------


def _capture(seen: dict[str, object], **kwargs: object) -> object:
    """Stand in for `Settings`, recording the keywords `load_settings` passed it."""
    seen.update(kwargs)
    return object()


def _option_help(command: typer.main.TyperGroup) -> str:
    """Return the help text of every option on the app and on each of its commands."""
    params = list(command.params)
    for subcommand in command.commands.values():
        params.extend(subcommand.params)
    texts = [getattr(param, "help", None) or "" for param in params]
    return "\n".join(texts)


SECRET_FIELDS = secret_fields()
FLAG_FIELDS = sorted(
    field
    for field in Settings.model_fields
    if field not in SECRET_FIELDS and field not in FILE_ONLY_FIELDS
)
GLOBAL_FIELDS = sorted(field.name for field in dataclasses.fields(GlobalOptions))


def test_every_project_setting_is_a_setting() -> None:
    unknown = sorted(set(FILE_ONLY_FIELDS) - set(Settings.model_fields))
    assert unknown == [], f"PROJECT_FIELDS names {unknown}, which are not fields of Settings"


def test_overrides_declare_every_flag_setting() -> None:
    assert sorted(config._Overrides.__annotations__) == FLAG_FIELDS


def test_every_flag_setting_is_a_global_option() -> None:
    assert GLOBAL_FIELDS == FLAG_FIELDS


def test_load_settings_passes_every_given_flag_through(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(config, "Settings", functools.partial(_capture, seen))
    given: dict[str, Any] = {field: f"value of {field}" for field in GLOBAL_FIELDS}
    load_settings(GlobalOptions(**given))
    assert seen == given


@pytest.mark.parametrize("field", FLAG_FIELDS)
def test_every_flag_setting_has_a_flag_naming_its_variable(field: str) -> None:
    command = typer.main.get_command(app)
    assert isinstance(command, typer.main.TyperGroup)
    assert f"(env: {env_var(field)})" in _option_help(command)
