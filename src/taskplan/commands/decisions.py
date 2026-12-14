"""`tp question decisions`: the decisions waiting on the owner, in this project or every registered one."""

from typing import Annotated

import typer
from loguru import logger

from ..board import OpenProject, open_projects
from ..decision_feed import DecisionEntry, build_feed, feed_data, merge_feeds
from ..options import runtime
from ..registry import load_registry, registry_path
from ..render.decisions import decisions_view
from .board import AllProjectsOption, GroupsOption, board_groups, check_board_flags

AllOption = Annotated[
    bool, typer.Option("--all", help="Also list decisions handed to the agent, and settled ones.")
]


def _all_projects(groups: frozenset[str], *, include_all: bool) -> list[DecisionEntry]:
    """Return one feed across every registered project in `groups`."""
    projects = open_projects(load_registry(registry_path()), groups)
    feeds: list[list[DecisionEntry]] = []
    for project in projects:
        if not isinstance(project, OpenProject):
            logger.warning("{} cannot be read: {}", project.name, project.message)
            continue
        feeds.append(build_feed(project.tasks, project.name, include_all=include_all))
    return merge_feeds(feeds)


def decisions_command(
    ctx: typer.Context,
    *,
    include_all: AllOption = False,
    all_projects: AllProjectsOption = False,
    group: GroupsOption = None,
) -> None:
    """List the decisions waiting on you: blocking first, then by what settling one frees.

    Settle one with `tp question decide ID N KEY`, `--recommended` or `--agent`.
    """
    rt = runtime(ctx)
    groups = board_groups(group)
    check_board_flags(rt, all_projects=all_projects, groups=groups)
    if all_projects:
        entries = _all_projects(groups, include_all=include_all)
    else:
        tasks = {task.id: task for task in rt.store().load_tasks()}
        entries = build_feed(tasks, include_all=include_all)
    brief = "\n".join(f"{entry.id}#{entry.n}" for entry in entries)
    rt.emitter.ok(feed_data(entries), decisions_view(entries), brief=brief)
