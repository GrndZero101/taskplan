"""What the project tab reads for one project, with no Textual.

`project_view` reads one project from the snapshot: its title line (`overview.project_title`), the
tab bar's context (`overview.project_context`) and its tree, done work included
(`data.project_tree`), which the screen lays out with `project_rows`. A project that cannot be read
now, because it closed on the last reload or its events cannot be read for the tree, gets no tree
and its error as `problem`, which the screen shows in the detail pane in place of a task.
"""

import dataclasses

from loguru import logger

from ..errors import TpError
from ..tree import Tree
from .data import Snapshot, project_tree
from .overview import project_context, project_detail, project_title
from .rows import CLOSED_PREFIX, error_text


@dataclasses.dataclass(frozen=True)
class ProjectView:
    """One project as the project tab reads it; `problem` is set when it cannot be read."""

    title: str
    tree: Tree | None
    problem: str | None = None
    context: str = ""


def unreadable(name: str, problem: str) -> ProjectView:
    """Return the view of project `name` when it cannot be read: no tree, and why.

    Args:
        name: The project's name.
        problem: Why it cannot be read, for the detail pane.

    Returns:
        A view with no tree, titled with the project's name.
    """
    return ProjectView(f"{name}  cannot be read", None, problem)


def project_view(snapshot: Snapshot, name: str) -> ProjectView:
    """Return project `name`'s title, tree and context, or why it cannot be read.

    Args:
        snapshot: The loaded projects.
        name: The project to show.

    Returns:
        The project's view; one with no tree and a `problem` when it cannot be read.
    """
    found = snapshot.projects.get(name)
    if found is None:
        return unreadable(name, project_detail(snapshot, f"{CLOSED_PREFIX}{name}"))
    try:
        tree = project_tree(found)
    except TpError as error:
        logger.exception("cannot build the tree of {}: {}", name, error)
        return unreadable(name, f"{name} cannot be read\n\n{error_text(error)}\n\nr reloads")
    return ProjectView(project_title(found), tree, None, project_context(found))
