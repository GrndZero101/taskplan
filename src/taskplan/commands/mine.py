"""`tp mine`: everything waiting on the owner, in this project or every registered one.

Its JSON items are lean unless `full` is set: no null or empty fields (`args.lean_fields`).
"""

import dataclasses
from typing import Annotated, Any

import typer
from loguru import logger
from rich.console import Group, RenderableType
from rich.text import Text

from ..board import OpenProject, open_projects, project_row
from ..decision_feed import DecisionCounts, waiting_counts
from ..options import runtime
from ..queue import Queue, build_queue, merge_queues, queue_data
from ..registry import load_registry, registry_path
from ..render.queue import queue_view
from ..waits import WaitReader, held_entries, unsatisfied
from .args import lean_fields
from .board import AllProjectsOption, GroupsOption, board_groups, check_board_flags

NowOption = Annotated[bool, typer.Option("--now", help="Only what you can act on now.")]


def _all_projects(groups: frozenset[str]) -> tuple[Queue, list[dict], DecisionCounts]:
    """Return one queue across the projects in `groups`, a row each, and the decisions waiting."""
    projects = open_projects(load_registry(registry_path()), groups)
    reader = WaitReader()
    queues: list[Queue] = []
    waiting = 0
    blocking = 0
    for project in projects:
        if not isinstance(project, OpenProject):
            logger.warning("{} cannot be read: {}", project.name, project.message)
            continue
        held = held_entries(unsatisfied(project.tasks.values(), reader))
        queues.append(build_queue(project.tasks, held, project.name))
        counts = waiting_counts(project.tasks.values())
        waiting += counts.waiting
        blocking += counts.blocking
    rows = [project_row(project) for project in projects]
    return merge_queues(queues), rows, DecisionCounts(waiting, blocking)


def _view(queue: Queue, decisions: DecisionCounts) -> RenderableType:
    """Return the queue, and a line naming the decisions that wait, when any do."""
    if not decisions.waiting:
        return queue_view(queue)
    line = f"{decisions.waiting} decisions waiting ({decisions.blocking} blocking): tp question decisions"
    return Group(queue_view(queue), Text(""), Text(line, style="bold yellow"))


def mine_command(
    ctx: typer.Context,
    *,
    now: NowOption = False,
    all_projects: AllProjectsOption = False,
    group: GroupsOption = None,
) -> None:
    """List what waits on you: what you can act on now first, the work it frees most first."""
    rt = runtime(ctx)
    groups = board_groups(group)
    check_board_flags(rt, all_projects=all_projects, groups=groups)
    if all_projects:
        queue, rows, decisions = _all_projects(groups)
    else:
        tasks = {task.id: task for task in rt.store().load_tasks()}
        held = held_entries(unsatisfied(tasks.values(), WaitReader()))
        queue, rows = build_queue(tasks, held), []
        decisions = waiting_counts(tasks.values())
    if now:
        queue = dataclasses.replace(queue, coming_up=[])
    brief = "\n".join(item.id for item in queue.now)
    data = queue_data(queue, rows)
    data["decisions_waiting"] = decisions.waiting
    shown = data if rt.settings.full else _lean_queue(data)
    rt.emitter.ok(shown, _view(queue, decisions), brief=brief)


def _lean_queue(data: dict[str, Any]) -> dict[str, Any]:
    """Return the queue's JSON with each item lean: no null or empty fields."""
    now = [lean_fields(item) for item in data["now"]]
    coming_up = [lean_fields(item) for item in data["coming_up"]]
    return data | {"now": now, "coming_up": coming_up}
