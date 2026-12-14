"""The board across projects: `tp status --all-projects` and `tp task list --all-projects`.

`open_projects` resolves every registry entry in the asked groups (`registry_check.entry_states`)
and, for each whose root holds a store, loads that project's own settings and tasks
(`_open_project`). An entry that cannot be read, for any reason, becomes a row with its error,
never a failure of the whole board. One `WaitReader` is shared by every project, so a project
waited on by several is read from git once.

`status_rows` then summarizes each open project as `tp status` would (`queries.summarize`), and
`list_items` filters each one's tasks as `tp task list` would, qualifying every id with its project.
The board reads working trees, since it is a live view; waits still read each `main_ref`.
"""

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .config import GlobalOptions, Settings, SettingsError, load_settings
from .counts import holder_counts
from .errors import TpError
from .models import Task
from .parents import unreconciled
from .queries import TaskFilter, filter_tasks, summarize
from .registry import Registry
from .registry_check import EntryState, entry_states
from .store import Store
from .waits import WaitReader, describe_waiting, unsatisfied


@dataclasses.dataclass(frozen=True)
class OpenProject:
    """A registered project whose store was read: its settings and tasks."""

    name: str
    group: str | None
    root: Path
    settings: Settings
    tasks: dict[str, Task]


@dataclasses.dataclass(frozen=True)
class ClosedProject:
    """A registered project whose store could not be read, and why."""

    name: str
    group: str | None
    root: Path | None
    code: str
    message: str


type BoardProject = OpenProject | ClosedProject


def _open_project(state: EntryState) -> BoardProject:
    """Return the project at a resolved entry, read with its own settings, or why it cannot be."""
    if state.root is None or not state.available:
        reason = state.error or f"{state.root} holds no .plan/"
        return ClosedProject(state.name, state.group, state.root, "E_PROJECT_UNAVAILABLE", reason)
    try:
        settings = load_settings(GlobalOptions(root=state.root), foreign=True)
    except SettingsError as exc:
        return ClosedProject(state.name, state.group, state.root, "E_VALIDATION", str(exc))
    try:
        tasks = Store.at(state.root, lock_timeout=settings.lock_timeout).load_tasks()
    except TpError as exc:
        return ClosedProject(state.name, state.group, state.root, str(exc.code), exc.message)
    by_id = {task.id: task for task in tasks}
    return OpenProject(state.name, state.group, state.root, settings, by_id)


def open_project(registry: Registry, name: str) -> BoardProject | None:
    """Return registered project `name`, read as `open_projects` reads it; None if not registered.

    Args:
        registry: The project registry.
        name: The registered project's name.

    Returns:
        The open project, or a closed one carrying its error; None when `name` is not registered.
    """
    for state in entry_states(registry, groups=frozenset()):
        if state.name == name:
            return _open_project(state)
    return None


def open_projects(registry: Registry, groups: frozenset[str]) -> list[BoardProject]:
    """Return every registered project in `groups` (all when empty), sorted by name.

    Args:
        registry: The project registry.
        groups: The group names to include; empty for every group.

    Returns:
        One open or closed project per matching registry entry.
    """
    return [_open_project(state) for state in entry_states(registry, groups=groups)]


def _row_head(project: BoardProject) -> dict[str, Any]:
    """Return the fields every board row has."""
    root = None if project.root is None else str(project.root)
    available = isinstance(project, OpenProject)
    return {"name": project.name, "group": project.group, "root": root, "available": available}


def project_row(project: BoardProject) -> dict[str, Any]:
    """Return a project's name, group, root and whether it was read, with the error if not.

    Args:
        project: The open or closed project.

    Returns:
        The row's fields; closed projects add an `error` with its code and message.
    """
    row = _row_head(project)
    if isinstance(project, ClosedProject):
        row["error"] = {"code": project.code, "message": project.message}
    return row


def status_row(project: BoardProject, reader: WaitReader) -> dict[str, Any]:
    """Return one project's row of `tp status --all-projects`.

    Args:
        project: The open or closed project.
        reader: Resolves waits on other projects.

    Returns:
        The project row; open projects add a `status` summary.
    """
    row = project_row(project)
    if isinstance(project, ClosedProject):
        return row
    unmet = unsatisfied(project.tasks.values(), reader)
    waiting = describe_waiting(unmet)
    counts = holder_counts(project.tasks, unmet.keys())
    guard = unreconciled(project.tasks, project.settings.require_parent)
    summary = summarize(project.tasks, project.settings.signoff_rules, waiting, guard)
    row["status"] = {
        "counts": summary.counts,
        "doing": summary.doing,
        "ready": summary.ready,
        "next": summary.next,
        "blocked": len(summary.blocked),
        "waiting": len(summary.waiting_on_projects),
        "progress": summary.progress,
        "unreconciled": len(summary.unreconciled),
        **dataclasses.asdict(counts),
    }
    return row


def status_rows(projects: list[BoardProject], reader: WaitReader) -> list[dict[str, Any]]:
    """Return every project's status row.

    Args:
        projects: The projects on the board.
        reader: Resolves waits on other projects.

    Returns:
        One row per project, in order.
    """
    return [status_row(project, reader) for project in projects]


@dataclasses.dataclass(frozen=True)
class BoardItem:
    """One task on the board across projects: its project, and the task."""

    project: str
    task: Task
    ready: bool

    @property
    def qualified_id(self) -> str:
        """Return the id with its project, e.g. `api:T-0012`."""
        return f"{self.project}:{self.task.id}"


def _project_items(project: OpenProject, wanted: TaskFilter, reader: WaitReader) -> list[BoardItem]:
    """Return one project's tasks matching `wanted`, each marked ready or not."""
    held = frozenset(unsatisfied(project.tasks.values(), reader))
    ready = {task.id for task in filter_tasks(project.tasks, TaskFilter(ready=True, held=held))}
    matched = filter_tasks(project.tasks, dataclasses.replace(wanted, held=held, limit=None))
    return [BoardItem(project.name, task, task.id in ready) for task in matched]


def list_items(
    projects: list[BoardProject], wanted: TaskFilter, reader: WaitReader
) -> list[BoardItem]:
    """Return the tasks matching `wanted` in every open project, at most `wanted.limit` in all.

    Args:
        projects: The projects on the board; closed ones are skipped.
        wanted: The `tp task list` filter.
        reader: Resolves waits on other projects.

    Returns:
        The matching tasks, each marked ready or not.
    """
    items: list[BoardItem] = []
    for project in projects:
        if isinstance(project, OpenProject):
            items.extend(_project_items(project, wanted, reader))
    return items[: wanted.limit] if wanted.limit is not None else items


def item_data(item: BoardItem, task_json: Mapping[str, Any]) -> dict[str, Any]:
    """Return a board item as `tp task list --all-projects --json` reports it: the id qualified.

    Args:
        item: The board item.
        task_json: The task's JSON-ready fields.

    Returns:
        A copy of `task_json` with the qualified `id`, `project` and `ready` set.
    """
    data = dict(task_json)
    data["id"] = item.qualified_id
    data["project"] = item.project
    data["ready"] = item.ready
    return data


def closed_rows(projects: list[BoardProject]) -> list[dict[str, Any]]:
    """Return the projects that could not be read, with why, for `tp task list --all-projects`.

    Args:
        projects: The projects on the board.

    Returns:
        A `name`, `code` and `message` row for each closed project.
    """
    closed = [project for project in projects if isinstance(project, ClosedProject)]
    return [
        {"name": project.name, "code": project.code, "message": project.message}
        for project in closed
    ]
