"""`tp plan focus` and `tp plan unfocus`: mark the milestones being driven to completion, or clear them."""

from typing import Annotated

import typer
from rich.text import Text

from .. import actions
from ..errors import ErrorCode, TpError
from ..focusing import focused_ids
from ..models import Task
from ..options import Runtime, qualify_subjects, runtime
from .args import task_ack

MilestoneIdsArg = Annotated[
    list[str],
    typer.Argument(help="Milestone ids.", show_default=False, callback=qualify_subjects),
]
OptionalIdsArg = Annotated[
    list[str] | None,
    typer.Argument(help="Milestone ids.", show_default=False, callback=qualify_subjects),
]
AllOption = Annotated[bool, typer.Option("--all", help="Clear focus on every milestone.")]


def _report(rt: Runtime, verb: str, changed: list[str]) -> None:
    """Report what changed, as acks (ids with --full), and the ids focused now."""
    tasks = {task.id: task for task in rt.store().load_tasks()}
    focused = focused_ids(tasks)
    data = {verb: _changed(tasks, changed, full=rt.settings.full), "focus": focused}
    line = f"{verb}: {', '.join(changed) or 'nothing changed'} · focus: {', '.join(focused) or '-'}"
    rt.emitter.ok(data, Text(line), brief="\n".join(focused))


def _changed(tasks: dict[str, Task], changed: list[str], *, full: bool) -> list[object]:
    """Return the milestones that changed: an ack each, or with --full their ids, as 0.9.0 did.

    Focus acts on several milestones at once, so it lists acks rather than writing one; it is the
    one command here whose --full output is not a task, hence its own choice.
    """
    if full:
        return list(changed)
    return [task_ack(tasks[milestone_id]) for milestone_id in changed]


def _focused(rt: Runtime) -> list[str]:
    """Return the ids of every focused milestone in the store."""
    return focused_ids({task.id: task for task in rt.store().load_tasks()})


def focus_command(ctx: typer.Context, ids: MilestoneIdsArg) -> None:
    """Focus milestones: shown first in the tree and the brief; `tp task next` offers their work first."""
    rt = runtime(ctx)
    changed = actions.focus(rt, actions.Focus(rt.settings.project, tuple(ids)))
    _report(rt, "focused", changed)


def unfocus_command(
    ctx: typer.Context, ids: OptionalIdsArg = None, *, all_milestones: AllOption = False
) -> None:
    """Clear focus on milestones, or on every one with --all."""  # noqa: DOC501 - a command's docstring is its --help
    if bool(ids) == all_milestones:
        raise TpError(
            ErrorCode.E_USAGE,
            "name the milestones to unfocus, or pass --all, not both",
            hint="tp plan unfocus M-0002, or tp plan unfocus --all",
        )
    rt = runtime(ctx)
    targets = _focused(rt) if all_milestones else list(ids or [])
    changed = actions.unfocus(rt, actions.Unfocus(rt.settings.project, tuple(targets)))
    _report(rt, "unfocused", changed)
