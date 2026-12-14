"""Where `tp ui` opens: its first tab, and the steps Escape goes back through; no Textual.

The flow: `ui_command` loads the snapshot, then asks `chosen_start` what the owner asked for:
`--start` first; else `--project NAME`, which opens on NAME; else the registry's `[ui] start`
(`start_setting`). Under `here`, the default, the project is the one the working directory is in
(`here_project`): the store found at or above it (`store.find_root`), then the registered project
whose root that is (`projects.project_name_for`). `start_steps` then turns that `StartChoice` into
the app's opening steps: Mine or Projects alone, or tab 3 on the project with Projects beneath so
Escape goes back to the global list. A project the snapshot did not load opens on Projects, and
`start_note` says why: the store is not registered, `--group` leaves it out, or it is unreadable.
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from ..projects import project_name_for
from ..registry import DEFAULT_START, Registry, StartTab, is_valid_name
from ..store import find_root
from .data import Snapshot
from .history import Step
from .keys import Tab
from .overview import NO_GROUP

PROJECTS: tuple[Step, ...] = (Step(Tab.projects),)
MINE: tuple[Step, ...] = (Step(Tab.mine),)


def start_setting(registry: Registry) -> StartTab:
    """Return the registry's `[ui] start`, or the default when the file sets none.

    Args:
        registry: The loaded registry.

    Returns:
        `here`, `projects` or `mine`.
    """
    if registry.ui is None:
        return DEFAULT_START
    return registry.ui.start


class Here(NamedTuple):
    """The store the working directory is in, and the registered name of its project."""

    root: Path | None  # None outside any store
    name: str | None  # None outside any store, or in one no entry names


def here_project(cwd: Path, registry: Registry, environ: Mapping[str, str] = os.environ) -> Here:
    """Return the store holding `cwd` and the registered project whose root it is.

    Args:
        cwd: The directory `tp ui` runs in.
        registry: The loaded registry.
        environ: The environment, read for the registry's base root.

    Returns:
        The store's root and the project's name, each None when there is none.
    """
    root = find_root(cwd)
    if root is None:
        return Here(None, None)
    return Here(root, project_name_for(root, registry, environ))


class StartChoice(NamedTuple):
    """What `tp ui` was asked to open on: a tab, and under `here` the project to show.

    `unregistered` is the root of the working directory's store when no registry entry names it.
    """

    setting: StartTab
    project: str | None
    unregistered: Path | None = None


def chosen_start(
    flag: StartTab | None,
    named: str | None,
    registry: Registry,
    cwd: Path,
    environ: Mapping[str, str] = os.environ,
) -> StartChoice:
    """Return where `tp ui` opens: `--start`, else `--project`, else `[ui] start`.

    Args:
        flag: The `--start` value, or None when not given.
        named: The `--project` value, or None when not given.
        registry: The loaded registry, holding the `[ui] start` setting.
        cwd: The directory `tp ui` runs in.
        environ: The environment, read for the registry's base root.

    Returns:
        The tab to open on and, for `here`, the project named or the working directory's.
    """
    if flag is not None:
        setting = flag
    elif named is not None:
        setting = StartTab.here
    else:
        setting = start_setting(registry)
    if setting is not StartTab.here:
        return StartChoice(setting, None)
    if named is not None:
        return StartChoice(setting, named)
    here = here_project(cwd, registry, environ)
    unregistered = here.root if here.name is None else None
    return StartChoice(setting, here.name, unregistered)


def _suggested_name(root: Path) -> str:
    """Return a registry name for the project at `root`: its folder's, when that is a valid one."""
    folder = root.name.lower()
    return folder if is_valid_name(folder) else "NAME"


def start_note(snapshot: Snapshot, registry: Registry, choice: StartChoice) -> str | None:
    """Return why `tp ui` opens on Projects instead of the project it was asked for, or None.

    Args:
        snapshot: The loaded projects.
        registry: The loaded registry, naming each project's group.
        choice: The tab, and the project, `tp ui` was asked to open on.

    Returns:
        How to register an unregistered store, that `--group` leaves the project out, or that it
        could not be read; None when the project opens, or none was asked for.
    """
    if choice.unregistered is not None:
        root = choice.unregistered
        command = f'tp projects add {_suggested_name(root)} "{root}"'
        return f"This folder's plan is not registered, so tp ui cannot show it: {command}"
    name = choice.project
    if name is None or name in snapshot.projects:
        return None
    entry = registry.projects.get(name)
    group = entry.group if entry is not None else None
    if snapshot.groups and group not in snapshot.groups:
        return f"{name} is in group {group or NO_GROUP}, which --group leaves out"
    return f"{name} could not be read; its row on Projects says why"


def start_steps(snapshot: Snapshot, choice: StartChoice) -> tuple[Step, ...]:
    """Return the steps `tp ui` opens with, oldest first; it shows the last.

    Args:
        snapshot: The loaded projects; a project it left out is not opened on.
        choice: The tab, and the project, `tp ui` was asked to open on.

    Returns:
        Mine alone, Projects alone, or Projects then tab 3 on the chosen project.
    """
    if choice.setting is StartTab.mine:
        return MINE
    if choice.project is None or choice.project not in snapshot.projects:
        return PROJECTS
    return (*PROJECTS, Step(Tab.project, choice.project))
