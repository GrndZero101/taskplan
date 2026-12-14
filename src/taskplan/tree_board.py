"""The tree board of `tp tree --all-projects`: every project's open milestones, a line each.

`tree_rows` is the entry point. For each project `board.open_projects` read, `tree_row` starts
from the row every board shares (`board.project_row`: name, group, root, whether it was read) and,
for a readable one, builds its tree as `tp tree` would (`tree.build_tree`, its waits read through
the shared `WaitReader`), then keeps only what the board shows: the project's progress, and one
`MilestoneLine` per milestone (`_lines`), without task rows, closed ones left out unless asked.
A row's `tree` member holds both, so the board's sort (`board_order`) reads its `progress`.
"""

import dataclasses
from typing import Any

from .board import BoardProject, ClosedProject, project_row
from .models import Status
from .tree import Health, MilestoneNode, Progress, TreeOptions, build_tree
from .waits import WaitReader, held_entries, unsatisfied

CLOSED = frozenset({str(Status.done), str(Status.cancelled)})


@dataclasses.dataclass(frozen=True)
class MilestoneLine:
    """One milestone on the tree board: who it is, its progress and its health; no task rows."""

    id: str
    title: str
    status: str
    focus: bool
    progress: Progress
    health: Health


def _line(node: MilestoneNode) -> MilestoneLine:
    """Return a milestone's line, its rows dropped."""
    return MilestoneLine(
        id=node.id,
        title=node.title,
        status=node.status,
        focus=node.focus,
        progress=node.progress,
        health=node.health,
    )


def _lines(nodes: list[MilestoneNode], *, with_done: bool) -> list[MilestoneLine]:
    """Return a line per milestone, leaving out closed ones unless `with_done`."""
    kept = [node for node in nodes if with_done or node.status not in CLOSED]
    return [_line(node) for node in kept]


def tree_row(project: BoardProject, reader: WaitReader, options: TreeOptions) -> dict[str, Any]:
    """Return one project's row of `tp tree --all-projects`.

    Args:
        project: The open or closed project.
        reader: Resolves waits on other projects.
        options: The tree's display options.

    Returns:
        The project row; open projects add a `tree` with progress and milestone lines.
    """
    row = project_row(project)
    if isinstance(project, ClosedProject):
        return row
    held = held_entries(unsatisfied(project.tasks.values(), reader))
    # No events: they only give a focused milestone's scope, which the board does not show.
    tree = build_tree(project.tasks, [], held, options)
    milestones = _lines(tree.milestones, with_done=options.with_done)
    row["tree"] = {"progress": tree.progress, "milestones": milestones}
    return row


def tree_rows(
    projects: list[BoardProject], reader: WaitReader, options: TreeOptions
) -> list[dict[str, Any]]:
    """Return every project's row of the tree board.

    Args:
        projects: The projects on the board.
        reader: Resolves waits on other projects.
        options: The tree's display options.

    Returns:
        One row per project, in order.
    """
    return [tree_row(project, reader, options) for project in projects]
