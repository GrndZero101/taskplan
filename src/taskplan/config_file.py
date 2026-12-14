"""The project config file, `.plan/config.toml`, and the settings source that reads it.

The file sits between the environment and the field defaults, so a setting resolves flag, then
environment variable, then config file, then default. Its keys are field names of `Settings`, and
only the project settings may appear in it:

    prefix = "T"
    verify_timeout = 600
    require_verify = true

The store is found the way git finds `.git`: `--root PATH` or `TP_ROOT` names the repo root,
`--project NAME` or `TP_PROJECT` names a registered project whose root it is (`projects.py`),
otherwise the nearest directory at or above the current one holding `.plan/`. A missing file is
fine; `tp init` writes one with the defaults.
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomli_w
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from .projects import settings_root

PLAN_DIR_NAME = ".plan"
CONFIG_FILE_NAME = "config.toml"
# The settings that locate the store. They are resolved before the file is read.
ROOT_FIELD = "root"
PROJECT_FIELD = "project"


class ConfigFileError(ValueError):
    """The config file is not valid TOML, or holds a key that is not a project setting."""


def find_config(start: Path) -> Path | None:
    """Return `.plan/config.toml` in the nearest directory at or above `start` holding `.plan/`.

    Args:
        start: The directory the search starts from.

    Returns:
        The config file's path, which need not exist, or `None` when no `.plan/` is found.
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        plan_dir = candidate / PLAN_DIR_NAME
        if plan_dir.is_dir():
            return plan_dir / CONFIG_FILE_NAME
    return None


def config_path(root: Path | None, cwd: Path) -> Path | None:
    """Return the config file for `root` when given, else the one found from `cwd`.

    Args:
        root: The repo root named by `--root` or `--project`, or `None`.
        cwd: The directory to search upwards from when no root is given.

    Returns:
        The config file's path, which need not exist, or `None` when no `.plan/` is found.
    """
    if root is not None:
        return root / PLAN_DIR_NAME / CONFIG_FILE_NAME
    return find_config(cwd)


def read_config_file(path: Path, allowed: tuple[str, ...]) -> dict[str, Any]:
    """Return the settings in the TOML file at `path`, rejecting any key not in `allowed`.

    Args:
        path: The TOML file to read.
        allowed: The setting names the file may hold.

    Returns:
        The file's settings, as parsed; pydantic validates them.

    Raises:
        ConfigFileError: When the file is not valid TOML or holds a key not in `allowed`.
    """
    try:
        loaded = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        msg = f"config file {path} is not valid TOML: {exc}"
        raise ConfigFileError(msg) from exc
    unknown = sorted(key for key in loaded if key not in allowed)
    if unknown:
        msg = (
            f"config file {path}: {', '.join(unknown)} is not a project setting of this tp. "
            "It may be a setting of a newer tp: upgrade with `uv tool upgrade taskplan`, or "
            "reinstall as docs/reference/install.md in the taskplan repository shows. "
            f"The project settings are {', '.join(sorted(allowed))}"
        )
        raise ConfigFileError(msg)
    return loaded


def write_config_file(path: Path, values: Mapping[str, Any]) -> None:
    """Write `values` to `path` as TOML, keys in the given order.

    Args:
        path: The file to write; its directory is created if missing.
        values: The settings to write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(dict(values)), encoding="utf-8", newline="\n")


class ConfigFileSource(PydanticBaseSettingsSource):
    """Settings from `.plan/config.toml`, for `Settings.settings_customise_sources`.

    List it after the init and environment sources: by then `current_state` holds `root` if a
    flag or the variable gave it.
    """

    def __init__(
        self, settings_cls: type[BaseSettings], *, allowed: tuple[str, ...], cwd: Path
    ) -> None:
        """Remember which keys the file may hold and where the search for `.plan/` starts.

        Args:
            settings_cls: The settings class this source feeds.
            allowed: The setting names the file may hold.
            cwd: The directory the search for `.plan/` starts from.
        """
        super().__init__(settings_cls)
        self.allowed = allowed
        self.cwd = cwd

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        """Unused, but abstract: `__call__` reads the whole file at once.

        Args:
            field: Unused.
            field_name: The name of the field, echoed back.

        Returns:
            A tuple of no value, the field name and `False`.
        """
        del field
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        """Return the file's settings, or none when there is no file.

        Returns:
            The settings read from the file, or an empty dict.
        """
        given = self.current_state.get(ROOT_FIELD)
        project = self.current_state.get(PROJECT_FIELD)
        root = settings_root(
            Path(given) if given is not None else None, project, require_store=False
        )
        path = config_path(root, self.cwd)
        if path is None or not path.is_file():
            return {}
        return read_config_file(path, self.allowed)
