"""`tp init`: create the `.plan/` store with its config and empty files. Safe to run again.

Existing files are never overwritten, except that `--prefix` updates the prefix in an existing
config file, and lines a newer `tp` ignores are appended to an existing `.plan/.gitignore`. The
result lists what was created or updated, so a second run reports nothing new.
"""

import dataclasses
from collections.abc import Mapping
from pathlib import Path

from .config_file import read_config_file, write_config_file
from .store import StorePaths

GITIGNORE_LINES = (".lock", ".hookstate", "loop.log", "*.tmp", ".verify/")


@dataclasses.dataclass(frozen=True)
class InitResult:
    """What `tp init` did."""

    root: str
    created: list[str]
    updated: list[str]


def default_config(prefix: str) -> dict[str, object]:
    """Return the settings a new `config.toml` starts with.

    Args:
        prefix: The task id prefix to record.

    Returns:
        The settings, by name.
    """
    return {
        "prefix": prefix,
        "milestone_prefix": "M",
        "doc_prefix": "D",
        "verify_timeout": 600,
        "verify_shell": "bash",
        "require_verify": True,
        "allow_skip_verify": True,
        "max_stop_blocks": 5,
    }


def _touch(path: Path, content: str, created: list[str], root: Path) -> None:
    """Create `path` with `content` unless it exists; note it in `created`."""
    if path.exists():
        return
    path.write_text(content, encoding="utf-8", newline="\n")
    created.append(path.relative_to(root).as_posix())


def ensure_gitignore_lines(path: Path, lines: tuple[str, ...]) -> bool:
    """Append each of `lines` missing from the `.gitignore` at `path`; True if it changed.

    Args:
        path: The `.gitignore`; created when absent.
        lines: The lines it must hold.

    Returns:
        True when the file was written.
    """
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    present = {line.strip() for line in existing.splitlines()}
    missing = [line for line in lines if line not in present]
    if not missing:
        return False
    separator = "" if not existing or existing.endswith("\n") else "\n"
    text = existing + separator + "".join(f"{line}\n" for line in missing)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def save_project_settings(
    config: Path,
    values: Mapping[str, object],
    defaults: Mapping[str, object],
    allowed: tuple[str, ...],
) -> bool:
    """Set `values` in the config file, removing each one equal to its default; True if changed.

    Leaving a default out keeps the file readable by a `tp` that predates the setting.

    Args:
        config: The config file; read if it exists, written if anything changes.
        values: The settings to set, by name.
        defaults: Each setting's default, by name.
        allowed: The setting names the file may hold.

    Returns:
        True when the file was written.
    """
    current = read_config_file(config, allowed) if config.exists() else {}
    updated = dict(current)
    for name, value in values.items():
        if value == defaults.get(name):
            updated.pop(name, None)
        else:
            updated[name] = value
    if updated == current:
        return False
    write_config_file(config, updated)
    return True


def _write_config(
    paths: StorePaths, prefix: str | None, allowed: tuple[str, ...], result: InitResult
) -> None:
    """Write a new config file, or update the prefix in an existing one."""
    if not paths.config.exists():
        write_config_file(paths.config, default_config(prefix or "T"))
        result.created.append(paths.config.relative_to(paths.root).as_posix())
        return
    if prefix is None:
        return
    values = read_config_file(paths.config, allowed)
    if values.get("prefix") == prefix:
        return
    values["prefix"] = prefix
    write_config_file(paths.config, values)
    result.updated.append(paths.config.relative_to(paths.root).as_posix())


def init_store(root: Path, prefix: str | None, allowed: tuple[str, ...]) -> InitResult:
    """Create `.plan/` under `root` with config, empty files and a `.gitignore`.

    Args:
        root: The repo root to create `.plan/` in.
        prefix: The task id prefix to record, or None to leave an existing one alone.
        allowed: The setting names the config file may hold.

    Returns:
        What was created and what was updated, relative to the root.
    """
    paths = StorePaths.for_root(root.resolve())
    result = InitResult(root=str(paths.root), created=[], updated=[])
    if not paths.plan_dir.exists():
        result.created.append(paths.plan_dir.relative_to(paths.root).as_posix() + "/")
    paths.docs.mkdir(parents=True, exist_ok=True)
    _write_config(paths, prefix, allowed, result)
    _touch(paths.tasks, "", result.created, paths.root)
    _touch(paths.events, "", result.created, paths.root)
    _touch(
        paths.gitignore,
        "".join(f"{line}\n" for line in GITIGNORE_LINES),
        result.created,
        paths.root,
    )
    if ensure_gitignore_lines(paths.gitignore, GITIGNORE_LINES):
        result.updated.append(paths.gitignore.relative_to(paths.root).as_posix())
    keep = paths.docs / ".gitkeep"
    _touch(keep, "", result.created, paths.root)
    return result
