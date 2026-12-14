"""What each registry entry points at on this host, and what `tp projects check` reports.

`entry_states` resolves every entry once (`registry.entry_root`) and records whether its root
exists and holds a `.plan/`; an entry that cannot be resolved, because `base_env` is unset, keeps
the error instead of a root. `registry_problems` turns those states into `Problem`s: a missing
path, a path with no store, two names for one root, and with `portable` every absolute path.
"""

import dataclasses
import os
from collections.abc import Mapping
from pathlib import Path

from .config_file import PLAN_DIR_NAME
from .errors import TpError
from .graph import Problem
from .registry import Registry, entry_root, is_absolute_path


@dataclasses.dataclass(frozen=True)
class EntryState:
    """One registry entry as this host sees it."""

    name: str
    group: str | None
    path: str
    root: Path | None
    exists: bool
    available: bool
    error: str | None


def entry_state(name: str, registry: Registry, environ: Mapping[str, str]) -> EntryState:
    """Return what entry `name` points at: its root, and whether that holds a store.

    Args:
        name: The registry entry to look at.
        registry: The registry holding the entry.
        environ: The environment its path is resolved against.

    Returns:
        The entry's state; its `error` is set when the root cannot be resolved.
    """
    entry = registry.projects[name]
    try:
        root = entry_root(name, registry, environ)
    except TpError as exc:
        return EntryState(
            name,
            entry.group,
            entry.path,
            root=None,
            exists=False,
            available=False,
            error=exc.message,
        )
    exists = root.is_dir()
    available = exists and (root / PLAN_DIR_NAME).is_dir()
    return EntryState(
        name, entry.group, entry.path, root=root, exists=exists, available=available, error=None
    )


def entry_states(
    registry: Registry,
    environ: Mapping[str, str] = os.environ,
    groups: frozenset[str] = frozenset(),
) -> list[EntryState]:
    """Return every entry's state, sorted by name; only those in `groups` when any are given.

    Args:
        registry: The registry to read.
        environ: The environment the paths are resolved against.
        groups: The groups to keep; empty keeps every entry.

    Returns:
        One state per entry, sorted by name.
    """
    states: list[EntryState] = []
    for name in sorted(registry.projects):
        group = registry.projects[name].group
        if groups and group not in groups:
            continue
        states.append(entry_state(name, registry, environ))
    return states


def _state_problem(state: EntryState) -> Problem | None:
    """Return what is wrong with one entry's root, or None."""
    if state.error is not None:
        return Problem("unresolved", state.name, state.error)
    if not state.exists:
        return Problem("path-missing", state.name, f"{state.name}: {state.root} does not exist")
    if not state.available:
        message = f"{state.name}: {state.root} holds no {PLAN_DIR_NAME}/; run `tp init` there"
        return Problem("no-store", state.name, message)
    return None


def _same_root_problems(states: list[EntryState]) -> list[Problem]:
    """Return a problem for each entry whose root another entry already names."""
    seen: dict[Path, str] = {}
    problems: list[Problem] = []
    for state in states:
        if state.root is None or not state.exists:
            continue
        key = state.root.resolve()
        first = seen.get(key)
        if first is None:
            seen[key] = state.name
            continue
        message = f"{state.name} and {first} both name {key}"
        problems.append(Problem("same-root", state.name, message))
    return problems


def registry_problems(states: list[EntryState], *, portable: bool = False) -> list[Problem]:
    """Return every problem in `states`; with `portable`, absolute paths too.

    Args:
        states: The entry states to check.
        portable: Also report entries whose path is absolute, which holds on this host only.

    Returns:
        The problems found, per entry first and then entries sharing a root.
    """
    problems: list[Problem] = []
    for state in states:
        problem = _state_problem(state)
        if problem is not None:
            problems.append(problem)
        if portable and is_absolute_path(state.path):
            message = f"{state.name}: {state.path} is absolute, so it holds on this host only"
            problems.append(Problem("absolute-path", state.name, message))
    problems.extend(_same_root_problems(states))
    return problems
