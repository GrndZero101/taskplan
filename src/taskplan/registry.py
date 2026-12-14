"""The project registry: one TOML file per host naming every project `tp` can reach.

    version = 1
    base_env = "SHARES_ROOT"

    [projects.api]
    path = "projects/acme/api"
    group = "services"

    [ui]
    start = "here"

The flow: `registry_path` locates the file (`TP_REGISTRY`, else the platform's user config
directory). `load_registry` reads it and `parse_registry` validates it into a `Registry`; a
missing file is an empty registry. `entry_root` turns one entry into a directory, through the
variable `base_env` names when its path is relative. A change goes through `update_registry`,
which holds the lock beside the file, loads it, applies one of `with_project`, `without_project`
or `with_base_env`, and writes the result back atomically with `dump_registry`. `stored_path`
decides how a directory given on the command line is written: relative to the base root when it
lies under it, so the file holds on every host, else absolute.

The registry is the host's, never a store's: nothing here reads or writes `.plan/`.
"""

import os
import re
import sys
import tomllib
from collections.abc import Callable, Mapping
from enum import StrEnum
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import tomli_w
from filelock import FileLock, Timeout
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .errors import ErrorCode, TpError
from .store import atomic_write_text

REGISTRY_ENV_VAR = "TP_REGISTRY"
REGISTRY_FILE_NAME = "projects.toml"
REGISTRY_DIR_NAME = "taskplan"
REGISTRY_VERSION = 1
NAME_PATTERN = r"^[a-z][a-z0-9-]*$"
ENV_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*$"
DEFAULT_REGISTRY_LOCK_TIMEOUT = 10.0
_FIX_HINT = "fix the file by hand, or point TP_REGISTRY at another one"
_NAME_RE = re.compile(NAME_PATTERN)
_ENV_NAME_RE = re.compile(ENV_NAME_PATTERN)


class ProjectEntry(BaseModel):
    """One project in the registry: where its repository root is, and its group."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1)
    group: str | None = Field(default=None, pattern=NAME_PATTERN)


class Launch(BaseModel):
    """The host's launch commands, each an exec list: `{cwd}` as a whole element is the root."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    terminal: list[str] | None = Field(default=None, min_length=1)
    browser: list[str] | None = Field(default=None, min_length=1)


class StartTab(StrEnum):
    """Where `tp ui` opens: on the project the working directory is in, on Projects, or on Mine."""

    here = "here"
    projects = "projects"
    mine = "mine"


DEFAULT_START = StartTab.here


class UiSettings(BaseModel):
    """The owner's own `tp ui` preferences: which tab it opens on."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: StartTab = DEFAULT_START


class Registry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    base_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    projects: dict[str, ProjectEntry] = Field(default_factory=dict)
    launch: Launch | None = None
    ui: UiSettings | None = None


def registry_error(file: Path, message: str, hint: str = _FIX_HINT) -> TpError:
    """Return the error for a registry file that cannot be used.

    Args:
        file: The registry file that failed.
        message: What is wrong with it.
        hint: The fix to suggest; the default points at editing or deleting the file.

    Returns:
        An `E_REGISTRY` error naming the file.
    """
    return TpError(
        ErrorCode.E_REGISTRY,
        f"registry {file}: {message}",
        details={"registry": str(file)},
        hint=hint,
    )


def registry_path(
    environ: Mapping[str, str] = os.environ,
    home: Path | None = None,
    platform: str = sys.platform,
) -> Path:
    """Return where this host's registry file is, whether or not it exists yet.

    `TP_REGISTRY` first; then `%APPDATA%` on Windows; then `$XDG_CONFIG_HOME`, else `~/.config`.

    Args:
        environ: The environment to read; replaced in tests.
        home: The home directory; the user's own when `None`.
        platform: The platform name; replaced in tests.

    Returns:
        The path of the registry file.
    """
    given = environ.get(REGISTRY_ENV_VAR)
    if given:
        return Path(given)
    appdata = environ.get("APPDATA")
    if platform == "win32" and appdata:
        return Path(appdata) / REGISTRY_DIR_NAME / REGISTRY_FILE_NAME
    config_home = environ.get("XDG_CONFIG_HOME")
    if config_home:
        return Path(config_home) / REGISTRY_DIR_NAME / REGISTRY_FILE_NAME
    base = home if home is not None else Path.home()
    return base / ".config" / REGISTRY_DIR_NAME / REGISTRY_FILE_NAME


def is_valid_name(name: str) -> bool:
    """Return True when `name` is a valid project or group name: lower case, digits, hyphens.

    Args:
        name: The name to test.

    Returns:
        Whether `name` matches the name pattern.
    """
    return _NAME_RE.fullmatch(name) is not None


def is_absolute_path(path: str) -> bool:
    """Return True when `path` is absolute on POSIX or on Windows (`/srv/x`, `C:/src/x`).

    Args:
        path: The path text to test.

    Returns:
        Whether `path` is absolute under either convention.
    """
    return PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()


def _check_version(raw: Mapping[str, Any], file: Path) -> None:
    """Raise unless the file names a version this `tp` reads.

    Args:
        raw: The parsed TOML of the registry file.
        file: The registry file, named in the error.

    Raises:
        TpError: `E_REGISTRY` when `version` is missing, not an integer, or newer than this `tp`.
    """  # noqa: DOC501, DOC502 - ruff reads `registry_error(...)` as a class; raises TpError
    version = raw.get("version")
    if not isinstance(version, int):
        raise registry_error(file, f"version must be the integer {REGISTRY_VERSION}")
    if version > REGISTRY_VERSION:
        raise registry_error(
            file,
            f"version {version} is newer than this tp reads ({REGISTRY_VERSION})",
            hint="upgrade with `uv tool upgrade taskplan`",
        )


def _check_entry(name: str, entry: ProjectEntry, registry: Registry, file: Path) -> None:
    """Raise unless the entry's name and path follow the registry's rules.

    Args:
        name: The project's name.
        entry: The project's entry.
        registry: The whole registry, for its `base_env`.
        file: The registry file, named in the error.

    Raises:
        TpError: `E_REGISTRY` when the name is invalid, the path has a backslash, or a relative path has
            no `base_env`.
    """  # noqa: DOC501, DOC502 - ruff reads `registry_error(...)` as a class; raises TpError
    if not is_valid_name(name):
        raise registry_error(file, f"project name {name!r} must match {NAME_PATTERN}")
    if "\\" in entry.path:
        raise registry_error(
            file, f"{name}: path {entry.path!r} uses \\; write paths with / on every platform"
        )
    if registry.base_env is None and not is_absolute_path(entry.path):
        raise registry_error(
            file,
            f"{name}: path {entry.path!r} is relative, but the file sets no base_env",
            hint="set base_env to the variable naming this host's root, or use an absolute path",
        )


def parse_registry(raw: Mapping[str, Any], file: Path) -> Registry:
    """Return the registry `raw` holds, or raise `E_REGISTRY` saying what is wrong with it.

    Args:
        raw: The parsed TOML of the registry file.
        file: The registry file, named in errors.

    Returns:
        The validated registry.

    Raises:
        TpError: `E_REGISTRY` when the version, a field or a project entry is invalid.
    """  # noqa: DOC501, DOC502 - ruff reads `registry_error(...)` as a class; raises TpError
    _check_version(raw, file)
    try:
        registry = Registry.model_validate(raw)
    except ValidationError as exc:
        raise registry_error(file, f"invalid: {exc}") from exc
    for name, entry in registry.projects.items():
        _check_entry(name, entry, registry, file)
    return registry


def empty_registry() -> Registry:
    """Return a registry with no projects, as a missing file reads.

    Returns:
        A registry at the current version holding no projects.
    """
    return Registry(version=REGISTRY_VERSION)


def load_registry(file: Path) -> Registry:
    """Return the registry in `file`; an empty one when the file does not exist.

    Args:
        file: The registry file to read.

    Returns:
        The registry the file holds.

    Raises:
        TpError: `E_REGISTRY` when the file is not valid TOML or not a valid registry.
    """  # noqa: DOC501, DOC502 - ruff reads `registry_error(...)` as a class; raises TpError
    if not file.is_file():
        return empty_registry()
    text = file.read_text(encoding="utf-8")
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise registry_error(file, f"not valid TOML: {exc}") from exc
    return parse_registry(raw, file)


def dump_registry(registry: Registry) -> str:
    """Return the file text for `registry`: version, base_env, projects by name, launch, ui.

    Args:
        registry: The registry to write out.

    Returns:
        The TOML text.
    """
    data: dict[str, Any] = {"version": registry.version}
    if registry.base_env is not None:
        data["base_env"] = registry.base_env
    projects: dict[str, dict[str, str]] = {}
    for name in sorted(registry.projects):
        entry = registry.projects[name]
        table = {"path": entry.path}
        if entry.group is not None:
            table["group"] = entry.group
        projects[name] = table
    if projects:
        data["projects"] = projects
    if registry.launch is not None:
        data["launch"] = registry.launch.model_dump(exclude_none=True)
    if registry.ui is not None:
        data["ui"] = registry.ui.model_dump(mode="json")
    return tomli_w.dumps(data)


def base_root(registry: Registry, environ: Mapping[str, str]) -> Path | None:
    """Return the directory `base_env` names on this host, or None when unset or empty.

    Args:
        registry: The registry holding `base_env`.
        environ: The environment to read it from.

    Returns:
        The base directory, or `None` when the registry names none or the variable is unset.
    """
    if registry.base_env is None:
        return None
    value = environ.get(registry.base_env)
    return Path(value) if value else None


def entry_root(name: str, registry: Registry, environ: Mapping[str, str] = os.environ) -> Path:
    """Return the repository root of project `name`, or raise `E_UNKNOWN_PROJECT`/`E_REGISTRY`.

    Args:
        name: The project's name.
        registry: The registry to look it up in.
        environ: The environment holding the base variable.

    Returns:
        The project's root: its absolute path, or its path under the base directory.

    Raises:
        TpError: `E_UNKNOWN_PROJECT` when the registry has no such project; `E_REGISTRY` when its
            path is relative and the base variable is not set.
    """  # noqa: DOC501 - ruff reads `unknown_project(...)` as a class; raises TpError
    entry = registry.projects.get(name)
    if entry is None:
        raise unknown_project(name)
    if is_absolute_path(entry.path):
        return Path(entry.path)
    base = base_root(registry, environ)
    if base is None:
        raise TpError(
            ErrorCode.E_REGISTRY,
            f"{name}: path {entry.path!r} is relative to ${registry.base_env}, which is not set",
            details={"project": name, "base_env": registry.base_env},
            hint=f"set {registry.base_env} to this host's root",
        )
    return base / entry.path


def unknown_project(name: str) -> TpError:
    """Return the error for a project name the registry does not hold.

    Args:
        name: The unknown project name.

    Returns:
        An `E_UNKNOWN_PROJECT` error naming it.
    """
    return TpError(
        ErrorCode.E_UNKNOWN_PROJECT,
        f"no project named {name!r} in the registry",
        details={"project": name},
        hint="list the registered projects with `tp projects list`",
    )


def stored_path(root: Path, registry: Registry, environ: Mapping[str, str] = os.environ) -> str:
    """Return how to write `root` in the registry: under the base root relative, else absolute.

    Args:
        root: The repository root to store.
        registry: The registry, for its `base_env`.
        environ: The environment holding the base variable.

    Returns:
        A `/`-separated path, relative to the base directory when `root` is under it.
    """
    resolved = root.resolve()
    base = base_root(registry, environ)
    if base is not None:
        base_resolved = base.resolve()
        if resolved.is_relative_to(base_resolved):
            return resolved.relative_to(base_resolved).as_posix()
    return resolved.as_posix()


def check_name(name: str, what: str = "project") -> None:
    """Raise `E_USAGE` unless `name` is a valid project or group name.

    Args:
        name: The name to check.
        what: What the name is for, `project` or `group`, used in the error.

    Raises:
        TpError: `E_USAGE` when `name` does not match the name pattern.
    """
    if is_valid_name(name):
        return
    raise TpError(
        ErrorCode.E_USAGE,
        f"{what} name {name!r} must match {NAME_PATTERN}",
        details={what: name},
        hint="use lower case letters, digits and hyphens, starting with a letter",
    )


def with_project(registry: Registry, *, name: str, entry: ProjectEntry) -> Registry:
    """Return `registry` with `name` added, or replaced when it is there already.

    Args:
        registry: The registry to start from; it is not changed.
        name: The project's name.
        entry: The project's entry.

    Returns:
        A copy of the registry holding the project.
    """
    check_name(name)
    if entry.group is not None:
        check_name(entry.group, "group")
    projects = dict(registry.projects)
    projects[name] = entry
    return registry.model_copy(update={"projects": projects})


def without_project(registry: Registry, *, name: str) -> Registry:
    """Return `registry` without `name`, or raise `E_UNKNOWN_PROJECT`.

    Args:
        registry: The registry to start from; it is not changed.
        name: The project to remove.

    Returns:
        A copy of the registry without the project.

    Raises:
        TpError: `E_UNKNOWN_PROJECT` when the registry has no such project.
    """  # noqa: DOC501, DOC502 - ruff reads `unknown_project(...)` as a class; raises TpError
    if name not in registry.projects:
        raise unknown_project(name)
    projects = {key: value for key, value in registry.projects.items() if key != name}
    return registry.model_copy(update={"projects": projects})


def with_base_env(registry: Registry, *, base_env: str) -> Registry:
    """Return `registry` with `base_env` set; refused while relative paths depend on another.

    Args:
        registry: The registry to start from; it is not changed.
        base_env: The name of the environment variable that holds this host's root.

    Returns:
        A copy of the registry with `base_env` set.

    Raises:
        TpError: `E_USAGE` when `base_env` is not a variable name, or projects hold paths relative
            to a different one.
    """
    if _ENV_NAME_RE.fullmatch(base_env) is None:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{base_env!r} is not an environment variable name",
            hint="name a variable such as SHARES_ROOT",
        )
    relative = sorted(
        name for name, entry in registry.projects.items() if not is_absolute_path(entry.path)
    )
    if relative and registry.base_env not in {None, base_env}:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{', '.join(relative)} hold paths relative to ${registry.base_env}",
            details={"base_env": registry.base_env, "relative": relative},
            hint="remove or re-add those projects first, so no path changes meaning",
        )
    return registry.model_copy(update={"base_env": base_env})


def update_registry(
    file: Path,
    change: Callable[[Registry], Registry],
    lock_timeout: float = DEFAULT_REGISTRY_LOCK_TIMEOUT,
) -> Registry:
    """Apply `change` to the registry in `file` under its lock, write it back, and return it.

    Args:
        file: The registry file; its directory is created when missing.
        change: Takes the current registry and returns the one to write.
        lock_timeout: Seconds to wait for the lock.

    Returns:
        The registry as written.

    Raises:
        TpError: `E_LOCKED` when another process holds the lock past `lock_timeout`.
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    lock_file = file.with_name(f"{file.name}.lock")
    lock = FileLock(lock_file, timeout=lock_timeout)
    try:
        lock.acquire()
    except Timeout as exc:
        raise TpError(
            ErrorCode.E_LOCKED,
            f"{lock_file} is held by another process ({exc})",
            details={"lock": str(lock_file), "timeout_s": lock_timeout},
            hint="wait for the other tp command to finish; delete the lock file only if none runs",
        ) from exc
    try:
        updated = change(load_registry(file))
        atomic_write_text(file, dump_registry(updated))
    finally:
        lock.release()
    return updated
