"""The TUI's data, with no Textual: a snapshot of every registered project's queue.

The flow: `load_snapshot` opens every registered project in the asked groups
(`board.open_projects`), builds each readable one's queue (`queue.build_queue`) into a
`ProjectSnapshot`, keeps each unreadable one as its `ClosedProject`, and merges the queues.
After an action, `reload_project` re-opens only the project acted on (`board.open_project`) and
merges again. `project_tree` builds one project's tree for the Project screen, done work included,
from the held tasks the load found. A later live mode calls `reload_project` when a store changes.

A snapshot keeps the `WaitReader` it was loaded with, so the Project and Unlock screens resolve
waits from the reads the load made, and its `OutsideProjects`, so the Unlock walk opens each
project `--group` left out once per load: a screen re-reads both each time it comes back to the
front, as it does when a dialog over it closes, and neither runs git or reopens a store again.
"""

import dataclasses
from pathlib import Path

from ..board import BoardProject, ClosedProject, OpenProject, open_project, open_projects
from ..errors import ErrorCode
from ..models import Task
from ..queue import Queue, build_queue, merge_queues
from ..registry import Registry
from ..scope import scope_events
from ..store import Store
from ..tree import Tree, TreeOptions, build_tree
from ..waits import WaitReader, WaitState, held_entries, unsatisfied


@dataclasses.dataclass(frozen=True)
class ProjectSnapshot:
    """One readable project as loaded: its root, its tasks, and its queue."""

    name: str
    root: Path
    tasks: dict[str, Task]
    queue: Queue
    group: str | None = None
    held: frozenset[str] = frozenset()
    unmet: dict[str, list[WaitState]] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class OutsideProjects:
    """The registered projects a snapshot's groups leave out, each opened on first use, once."""

    opened: dict[str, BoardProject | None] = dataclasses.field(default_factory=dict)

    def open(self, registry: Registry, name: str) -> BoardProject | None:
        """Return project `name` as opened the first time it was asked for.

        Args:
            registry: The project registry.
            name: The registered project's name.

        Returns:
            The project, readable or not; None when the registry no longer names it.
        """
        if name not in self.opened:
            self.opened[name] = open_project(registry, name)
        return self.opened[name]


@dataclasses.dataclass(frozen=True)
class Snapshot:
    """Every project the TUI shows: the readable ones, the unreadable ones, and one merged queue.

    `reader` is the wait reader the snapshot was loaded with, and `outside` the projects beyond
    `groups` that the Unlock walk has opened; both live as long as the snapshot.
    """

    projects: dict[str, ProjectSnapshot]
    closed: list[ClosedProject]
    queue: Queue
    groups: frozenset[str] = frozenset()
    reader: WaitReader = dataclasses.field(default_factory=WaitReader, compare=False, repr=False)
    outside: OutsideProjects = dataclasses.field(
        default_factory=OutsideProjects, compare=False, repr=False
    )


def _project_snapshot(project: OpenProject, reader: WaitReader) -> ProjectSnapshot:
    """Return the snapshot of one readable project."""
    unmet = unsatisfied(project.tasks.values(), reader)
    held = held_entries(unmet)
    queue = build_queue(project.tasks, held, project.name)
    held_ids = frozenset(unmet)
    return ProjectSnapshot(
        project.name, project.root, project.tasks, queue, project.group, held_ids, unmet
    )


def _merged(
    projects: dict[str, ProjectSnapshot],
    closed: list[ClosedProject],
    groups: frozenset[str],
    reader: WaitReader,
) -> Snapshot:
    """Return a snapshot of `projects` and `closed`, with their queues merged, read by `reader`."""
    queue = merge_queues(project.queue for project in projects.values())
    return Snapshot(projects, closed, queue, groups, reader)


def load_snapshot(groups: frozenset[str], registry: Registry, reader: WaitReader) -> Snapshot:
    """Return every registered project in `groups` (all when empty), as `tp mine` sees them.

    Args:
        groups: The registry groups to read; empty means every project.
        registry: The project registry.
        reader: The reader of cross-project waits, kept by the snapshot for its screens.

    Returns:
        The snapshot of the readable projects, the unreadable ones, and their merged queue.
    """
    projects: dict[str, ProjectSnapshot] = {}
    closed: list[ClosedProject] = []
    for project in open_projects(registry, groups):
        if isinstance(project, OpenProject):
            projects[project.name] = _project_snapshot(project, reader)
        else:
            closed.append(project)
    return _merged(projects, closed, groups, reader)


def reload_project(
    snapshot: Snapshot, name: str, registry: Registry, reader: WaitReader
) -> Snapshot:
    """Return `snapshot` with project `name` read again; every other project is kept as it was.

    Args:
        snapshot: The snapshot to update.
        name: The project to read again.
        registry: The project registry.
        reader: The reader of cross-project waits, kept by the new snapshot for its screens.

    Returns:
        A new snapshot, with its queue merged again and nothing outside its groups opened yet.
    """
    projects = {key: value for key, value in snapshot.projects.items() if key != name}
    closed = [project for project in snapshot.closed if project.name != name]
    reopened = open_project(registry, name)
    if isinstance(reopened, OpenProject):
        projects[name] = _project_snapshot(reopened, reader)
    elif reopened is not None:
        closed.append(reopened)
    ordered = dict(sorted(projects.items()))
    return _merged(ordered, sorted(closed, key=_closed_name), snapshot.groups, reader)


def _closed_name(project: ClosedProject) -> str:
    """Return the sort key of an unreadable project: its name."""
    return project.name


def untracked(snapshot: Snapshot) -> list[str]:
    """Return the registered projects with no `.plan/` to read, as `tp status` leaves them out.

    Args:
        snapshot: The loaded projects.

    Returns:
        Their names, sorted.
    """
    names = [
        project.name
        for project in snapshot.closed
        if project.code == ErrorCode.E_PROJECT_UNAVAILABLE
    ]
    return sorted(names)


def broken(snapshot: Snapshot) -> list[ClosedProject]:
    """Return the projects that have a store or config that could not be read.

    Args:
        snapshot: The loaded projects.

    Returns:
        The closed projects that are not untracked, in snapshot order.
    """
    return [
        project for project in snapshot.closed if project.code != ErrorCode.E_PROJECT_UNAVAILABLE
    ]


def project_tree(project: ProjectSnapshot) -> Tree:
    """Return one project's tree, as `tp tree --done` builds it: done work included.

    Its held tasks are the ones the snapshot's load found, so building it runs no git.

    Args:
        project: The project's snapshot.

    Returns:
        The project's tree, closed rows too; the project tab filters them.
    """
    held = held_entries(project.unmet)
    store = Store.at(project.root)
    events = scope_events(project.tasks, store.load_events)
    return build_tree(project.tasks, events, held, TreeOptions(with_done=True))
