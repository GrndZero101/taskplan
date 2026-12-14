"""Reaching a registered project: names to roots, roots to names, and qualified ids.

`settings_root` is the one place a store's root is chosen from the run settings: `--root` /
`TP_ROOT`, or `--project` / `TP_PROJECT` looked up with `project_root`, never both. The config
file source (`config_file.ConfigFileSource`) and `options.Runtime` both call it, so a project's own
`.plan/config.toml` governs a command aimed at it. `split_qualified` parses `api:T-0012`; the id
arguments' callback, `options.qualify_subject`, uses it to aim a command at that project.
`project_name_for` is the reverse lookup: which registered name, if any, a root has.
"""

import dataclasses
import os
from collections.abc import Mapping
from pathlib import Path

from .errors import ErrorCode, TpError
from .models import QUALIFIED_ID_PATTERN, canonical_id
from .registry import (
    Registry,
    base_root,
    entry_root,
    is_absolute_path,
    load_registry,
    registry_path,
)

PLAN_DIR_NAME = ".plan"
QUALIFIED_RE = QUALIFIED_ID_PATTERN


@dataclasses.dataclass(frozen=True)
class QualifiedId:
    """An id as given: `project` is None for a bare id such as `T-0012`."""

    project: str | None
    id: str


def canonical_ref(raw: str) -> str:
    """Return an id, bare or after a project, with the id in full: `api:t-3` is `api:T-0003`.

    Args:
        raw: An id as given, perhaps qualified with a project.

    Returns:
        The same reference with its id expanded by `canonical_id`.
    """
    project, colon, rest = raw.rpartition(":")
    if not colon:
        return canonical_id(raw)
    return f"{project}:{canonical_id(rest)}"


def split_qualified(value: str) -> QualifiedId:
    """Return `api:T-0012` as project `api` and id `T-0012`; anything else as a bare id.

    Args:
        value: An id, bare or qualified with a project.

    Returns:
        The project, `None` when bare, and the id.
    """
    match = QUALIFIED_RE.fullmatch(value)
    if match is None:
        return QualifiedId(project=None, id=value)
    return QualifiedId(project=match["project"], id=match["id"])


def project_root(
    name: str,
    *,
    require_store: bool = True,
    file: Path | None = None,
    environ: Mapping[str, str] = os.environ,
) -> Path:
    """Return the root of registered project `name`.

    Raises `E_UNKNOWN_PROJECT` for a name the registry lacks and, with `require_store`,
    `E_PROJECT_UNAVAILABLE` when the root holds no `.plan/`.

    Args:
        name: The registered project name.
        require_store: Refuse a root that holds no `.plan/`.
        file: The registry file; defaults to the one `environ` names.
        environ: The environment, read for the registry path and base root.

    Returns:
        The project's root directory.

    Raises:
        TpError: `E_UNKNOWN_PROJECT` for a name the registry lacks, `E_PROJECT_UNAVAILABLE`
            when `require_store` is set and the root holds no `.plan/`.
    """
    registry_file = file if file is not None else registry_path(environ)
    root = entry_root(name, load_registry(registry_file), environ)
    if require_store and not (root / PLAN_DIR_NAME).is_dir():
        raise TpError(
            ErrorCode.E_PROJECT_UNAVAILABLE,
            f"project {name} is registered at {root}, but no {PLAN_DIR_NAME}/ is there",
            details={"project": name, "root": str(root)},
            hint="clone it at that path on this host, or fix the entry with `tp projects add`",
        )
    return root


def settings_root(
    root: Path | None, project: str | None, *, require_store: bool = True
) -> Path | None:
    """Return the root the run settings name: `root`, `project`'s root, or None for neither.

    Args:
        root: The root from `--root` or `TP_ROOT`.
        project: The project from `--project` or `TP_PROJECT`.
        require_store: Refuse a project root that holds no `.plan/`.

    Returns:
        `root`, the project's root, or `None` when neither is given.

    Raises:
        TpError: `E_USAGE` when both `root` and `project` are given.
    """
    if root is not None and project is not None:
        raise TpError(
            ErrorCode.E_USAGE,
            f"both a root ({root}) and a project ({project}) were given",
            details={"root": str(root), "project": project},
            hint="pass --project or --root, not both; check TP_ROOT and TP_PROJECT too",
        )
    if project is not None:
        return project_root(project, require_store=require_store)
    return root


def project_name_for(
    root: Path, registry: Registry, environ: Mapping[str, str] = os.environ
) -> str | None:
    """Return the registered name whose root is `root`, or None when no entry names it.

    Args:
        root: The project root to look up.
        registry: The loaded registry.
        environ: The environment, read for the base root.

    Returns:
        The first matching name in sorted order, or `None`.
    """
    wanted = root.resolve()
    has_base = base_root(registry, environ) is not None
    for name in sorted(registry.projects):
        if not has_base and not is_absolute_path(registry.projects[name].path):
            continue  # unresolvable on this host, so it cannot be `root`
        if entry_root(name, registry, environ).resolve() == wanted:
            return name
    return None
