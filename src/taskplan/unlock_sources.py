"""What the unlock walk reads: every registered project's working tasks, or why it has none.

A wait crosses groups, so the walk reads every registered project whatever `--group` says.
`registry_sources` opens them all (`board.open_projects`) and files each with `add_project`: a
readable project's tasks under `stores`, an unreadable one's code and message under `unreadable`
(`closed_reason`). `tp plan unlock` reads them whole; the Unlock screen starts from its snapshot and
adds, through `board.open_project` and `add_project`, the projects its `--group` left out.
"""

import dataclasses

from .board import BoardProject, ClosedProject, OpenProject, open_projects
from .models import Task
from .registry import Registry


@dataclasses.dataclass
class UnlockSources:
    """Each readable project's working tasks, and why each unreadable one could not be read."""

    stores: dict[str, dict[str, Task]] = dataclasses.field(default_factory=dict)
    unreadable: dict[str, str] = dataclasses.field(default_factory=dict)

    def has(self, name: str) -> bool:
        """Return True when project `name` is filed already, readable or not.

        Args:
            name: The registered project's name.

        Returns:
            Whether `name` is in `stores` or `unreadable`.
        """
        return name in self.stores or name in self.unreadable


def closed_reason(project: ClosedProject) -> str:
    """Return why `project` could not be read, as its code and message.

    Args:
        project: The project that could not be read.

    Returns:
        `E_VALIDATION: bad config`, say.
    """
    return f"{project.code}: {project.message}"


def add_project(sources: UnlockSources, project: BoardProject) -> None:
    """File `project` in `sources`: its tasks when it was read, else why it was not.

    Args:
        sources: The sources to add to.
        project: The opened project, readable or not.
    """
    if isinstance(project, OpenProject):
        sources.stores[project.name] = project.tasks
        return
    sources.unreadable[project.name] = closed_reason(project)


def registry_sources(registry: Registry) -> UnlockSources:
    """Return every registered project's tasks, or why it could not be read, in every group.

    Args:
        registry: The project registry.

    Returns:
        The sources of the walk.
    """
    sources = UnlockSources()
    for project in open_projects(registry, frozenset()):
        add_project(sources, project)
    return sources
