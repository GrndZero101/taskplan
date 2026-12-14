"""`tp tree`: every milestone with its health, and who holds each task.

With `--all-projects` it hands over to `board.board_tree`: a line per open milestone in every
registered project.

Its JSON is lean unless `full` is set: each milestone and task row without its null or empty
fields (`_lean_tree`, through `args.lean_fields`).
"""

import sys
from typing import Annotated, Any

import typer

from ..errors import ErrorCode, TpError, task_not_found
from ..models import Kind, Task
from ..options import Runtime, expand_id, runtime
from ..projects import project_name_for
from ..registry import load_registry, registry_path
from ..render.lines import connectors_for
from ..render.progress import glyphs_for
from ..render.tree import render_tree
from ..scope import scope_events
from ..tree import TreeOptions, build_tree, tree_data
from ..waits import WaitReader, held_entries, unsatisfied
from .args import lean_fields
from .board import (
    AllProjectsOption,
    BoardOrder,
    DescOption,
    GroupsOption,
    SortOption,
    board_groups,
    board_tree,
    check_board_flags,
)

MilestoneArg = Annotated[
    str | None,
    typer.Argument(
        help="Show only this milestone, in full.", show_default=False, callback=expand_id
    ),
]
AllOption = Annotated[bool, typer.Option("--all", help="Expand every milestone.")]
DoneOption = Annotated[bool, typer.Option("--done", help="List done and cancelled tasks too.")]
FocusOption = Annotated[bool, typer.Option("--focus", help="Only focused milestones.")]


def _check_tree_board(milestone_id: str | None, *, all_milestones: bool) -> None:
    """Raise `E_USAGE` for what the tree board cannot show: one milestone, or every row.

    Raises:
        TpError: `E_USAGE` when a milestone id or `--all` is given.
    """
    if milestone_id is not None or all_milestones:
        raise TpError(
            ErrorCode.E_USAGE,
            "--all-projects shows one line per milestone, so takes no milestone id or --all",
            hint="tp --project NAME tree M-ID",
        )


def _check_milestone(tasks: dict[str, Task], milestone_id: str) -> None:
    """Raise when `milestone_id` names no task, or a task that is not a milestone.

    Raises:
        TpError: `E_USAGE` when it is not a milestone, or the not-found error when no task has
            that id.
    """  # noqa: DOC501 - ruff reads `raise task_not_found(...)` as a class; it raises TpError
    found = tasks.get(milestone_id)
    if found is None:
        raise task_not_found(milestone_id)
    if found.kind is not Kind.milestone:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{milestone_id} is a {found.kind}; tp tree ID takes a milestone",
            details={"id": milestone_id, "parent": found.parent},
            hint=f"tp tree {found.parent}" if found.parent else "tp tree",
        )


def _project_tree(rt: Runtime, options: TreeOptions, *, expand: bool, lines: bool) -> None:
    """Report one project's tree: its line, then focused milestones in full and others folded."""
    store = rt.store()
    tasks = {task.id: task for task in store.load_tasks()}
    if options.only is not None:
        _check_milestone(tasks, options.only)
    entries = held_entries(unsatisfied(tasks.values(), WaitReader()))
    tree = build_tree(tasks, scope_events(tasks, store.load_events), entries, options)
    root = rt.root()
    # The project's registered name; a store no registry entry names goes by its directory.
    name = project_name_for(root, load_registry(registry_path())) or root.name
    icons = glyphs_for(rt.settings.icons, sys.stdout.encoding)
    connectors = connectors_for(icons) if lines else None
    human = render_tree(tree, expand_all=expand, icons=icons, name=name, lines=connectors)
    data = tree_data(tree)
    rt.emitter.ok(data if rt.settings.full else _lean_tree(data), human)


def _lean_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return each task row as its lean object."""
    return [lean_fields(row) for row in rows]


def _lean_milestone(node: dict[str, Any]) -> dict[str, Any]:
    """Return a milestone node as its lean object, its children and gates lean too."""
    lean = lean_fields(node)
    for name in ("children", "gates"):
        if name in lean:
            lean[name] = _lean_rows(lean[name])
    return lean


def _lean_tree(data: dict[str, Any]) -> dict[str, Any]:
    """Return the tree's JSON with every milestone and task row lean; `progress` as it is."""
    milestones = [_lean_milestone(node) for node in data["milestones"]]
    unparented = _lean_rows(data["unparented"])
    return data | {"milestones": milestones, "unparented": unparented}


# Each flag is a parameter typer reads; they are passed on whole, as `BoardOrder` and `TreeOptions`.
def tree_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    milestone_id: MilestoneArg = None,
    *,
    all_milestones: AllOption = False,
    done: DoneOption = False,
    focus: FocusOption = False,
    all_projects: AllProjectsOption = False,
    group: GroupsOption = None,
    sort: SortOption = None,
    desc: DescOption = False,
) -> None:
    """Show every milestone, its health, and the state and holder of each task."""
    rt = runtime(ctx)
    groups = board_groups(group)
    order = BoardOrder(by=sort, descending=desc)
    check_board_flags(rt, all_projects=all_projects, groups=groups, sorting=order.given)
    if all_projects:
        _check_tree_board(milestone_id, all_milestones=all_milestones)
        options = TreeOptions(focus_only=focus, with_done=done)
        board_tree(rt, groups, order, options, lines=rt.settings.tree_lines)
        return
    options = TreeOptions(only=milestone_id, focus_only=focus, with_done=done)
    expand = all_milestones or milestone_id is not None
    _project_tree(rt, options, expand=expand, lines=rt.settings.tree_lines)
