"""`--all-projects` on `tp status`, `tp task list` and `tp tree`: the boards across every project.

`status_command` and `list_command` (in `query.py`) hand over to `board_status` and `board_list`
when `--all-projects` is given, and `tree_command` (in `tree.py`) to `board_tree`. Both read the host's registry, open each project in the asked
groups (`board.open_projects`), and report a project that cannot be read as a row, not a failure.
`check_board_flags` refuses `--group`, `--sort` or `--desc` without `--all-projects`, and `--all-projects` aimed at one
project with `--project` or `--root`. `render/board.py` draws the status board, `render/tree_board.py` the tree board.
"""

import dataclasses
import sys
from typing import Annotated, Any

import typer
from loguru import logger
from rich.table import Table

from ..board import BoardItem, closed_rows, item_data, list_items, open_projects, status_rows
from ..board_order import BoardSort, sorted_rows
from ..errors import ErrorCode, TpError
from ..options import Runtime
from ..output import out
from ..progress import Totals, totals_of
from ..queries import TaskFilter
from ..registry import load_registry, registry_path
from ..render.board import status_view
from ..render.lines import connectors_for
from ..render.progress import glyphs_for
from ..render.table import status_text
from ..render.tree_board import tree_board_view
from ..tree import TreeOptions
from ..tree_board import tree_rows
from ..waits import WaitReader
from .list_rows import listed_data

AllProjectsOption = Annotated[
    bool, typer.Option("--all-projects", help="Every registered project, from the registry.")
]
GroupsOption = Annotated[
    list[str] | None,
    typer.Option(
        "--group", help="With --all-projects, only these groups; repeat or comma-separate."
    ),
]

SortOption = Annotated[
    BoardSort | None,
    typer.Option(
        "--sort",
        help="With --all-projects, order by name (the default), done or milestones percent.",
        show_default=False,
    ),
]
DescOption = Annotated[
    bool, typer.Option("--desc", help="With --sort, highest first, or Z to A for name.")
]


@dataclasses.dataclass(frozen=True)
class BoardOrder:
    """How `tp status --all-projects` orders its rows: `--sort` and `--desc`."""

    by: BoardSort | None = None
    descending: bool = False

    @property
    def given(self) -> bool:
        """Return True when either flag was given."""
        return self.by is not None or self.descending


def board_groups(given: list[str] | None) -> frozenset[str]:
    """Return the groups named by repeated or comma-separated `--group` values.

    Args:
        given: The raw `--group` values, or None when the flag was not used.

    Returns:
        The distinct, stripped group names; empty when none were given.
    """
    names: set[str] = set()
    for value in given or []:
        for part in value.split(","):
            if part.strip():
                names.add(part.strip())
    return frozenset(names)


def check_board_flags(
    rt: Runtime, *, all_projects: bool, groups: frozenset[str], sorting: bool = False
) -> None:
    """Raise `E_USAGE` for `--group` or `--sort` alone, or `--all-projects` beside `--project`.

    Args:
        rt: The runtime, whose settings say whether `--project` or `--root` was given.
        all_projects: Whether `--all-projects` was passed.
        groups: The `--group` names asked for.
        sorting: Whether `--sort` or `--desc` was passed.

    Raises:
        TpError: `E_USAGE` when the flags do not fit together.
    """
    if groups and not all_projects:
        raise TpError(
            ErrorCode.E_USAGE,
            "--group needs --all-projects",
            hint="tp status --all-projects --group services",
        )
    if sorting and not all_projects:
        raise TpError(
            ErrorCode.E_USAGE,
            "--sort and --desc order the board, so need --all-projects",
            hint="tp status --all-projects --sort done --desc",
        )
    if all_projects and (rt.settings.project is not None or rt.settings.root is not None):
        raise TpError(
            ErrorCode.E_USAGE,
            "--all-projects reads every registered project, so takes no --project or --root",
            hint="drop --project / --root, and TP_PROJECT / TP_ROOT",
        )


def _totals(rows: list[dict[str, Any]]) -> Totals:
    """Return the work and milestones summed over every project that could be read."""
    readable = [row["status"]["progress"] for row in rows if row["available"]]
    return totals_of(readable)


def board_status(rt: Runtime, groups: frozenset[str], order: BoardOrder) -> None:
    """Report `tp status` for every registered project in `groups`, in `order`, and their total.

    Args:
        rt: The runtime whose emitter reports the board.
        groups: The registry groups to read; empty means every project.
        order: The `--sort` and `--desc` choice.
    """
    file = registry_path()
    projects = open_projects(load_registry(file), groups)
    by = order.by or BoardSort.alphabetical
    rows = sorted_rows(status_rows(projects, WaitReader()), by, descending=order.descending)
    totals = _totals(rows)
    data = {"registry": str(file), "projects": rows, "totals": totals}
    brief = "\n".join(row["name"] for row in rows)
    icons = glyphs_for(rt.settings.icons, sys.stdout.encoding)
    rt.emitter.ok(data, status_view(rows, totals, icons, out), brief=brief)


def board_tree(
    rt: Runtime, groups: frozenset[str], order: BoardOrder, options: TreeOptions, *, lines: bool
) -> None:
    """Report every registered project in `groups`, in `order`: its line and open milestones.

    Args:
        rt: The runtime whose emitter reports the board.
        groups: The registry groups to read; empty means every project.
        order: The `--sort` and `--desc` choice.
        options: What the tree shows and how it is cut.
        lines: Whether to draw connector lines.
    """
    file = registry_path()
    projects = open_projects(load_registry(file), groups)
    rows = tree_rows(projects, WaitReader(), options)
    by = order.by or BoardSort.alphabetical
    rows = sorted_rows(rows, by, descending=order.descending, section="tree")
    data = {"registry": str(file), "projects": rows}
    brief = "\n".join(row["name"] for row in rows)
    icons = glyphs_for(rt.settings.icons, sys.stdout.encoding)
    connectors = connectors_for(icons) if lines else None
    view = tree_board_view(rows, icons, focus_only=options.focus_only, lines=connectors)
    rt.emitter.ok(data, view, brief=brief)


def _items_table(items: list[BoardItem]) -> Table:
    """Return one row per task, its id qualified with its project."""
    table = Table(show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("P", justify="right")
    table.add_column("Kind")
    table.add_column("Title", overflow="fold")
    table.add_column("Ready", justify="center")
    for item in items:
        task = item.task
        ready = "*" if item.ready else ""
        status = status_text(task.status)
        table.add_row(
            item.qualified_id, status, str(task.priority), str(task.kind), task.title, ready
        )
    return table


def board_list(
    rt: Runtime,
    wanted: TaskFilter,
    groups: frozenset[str],
    *,
    fail_empty: bool,
    full_rows: bool = False,
) -> None:
    """Report `tp task list` across every registered project in `groups`.

    Each task is written as `tp task list` writes it (`list_rows.listed_data`): a row by default, a
    lean task with `full_rows`, the whole task with the global `--full`; its id qualified.

    Args:
        rt: The runtime whose emitter reports the tasks, and whose settings say `--full`.
        wanted: The filter each task must match.
        groups: The registry groups to read; empty means every project.
        fail_empty: Whether no matching task is an error.
        full_rows: Whether `--full-rows` asks for task objects in place of rows.

    Raises:
        TpError: `E_EMPTY` when `fail_empty` is set and no task matches.
    """
    projects = open_projects(load_registry(registry_path()), groups)
    items = list_items(projects, wanted, WaitReader())
    unavailable = closed_rows(projects)
    for row in unavailable:
        logger.warning("{} cannot be read: {}", row["name"], row["message"])
    if fail_empty and not items:
        raise TpError(ErrorCode.E_EMPTY, "no task matches the filters in any project")
    full = rt.settings.full
    tasks = [
        item_data(item, listed_data(item.task, full=full, full_rows=full_rows)) for item in items
    ]
    data = {"tasks": tasks, "unavailable": unavailable}
    brief = "\n".join(item.qualified_id for item in items)
    rt.emitter.ok(data, _items_table(items), brief=brief)
