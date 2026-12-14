"""`tp plan reconcile`: the worksheet of orphans and the milestones they could be filed under."""

import dataclasses
import subprocess
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..docs import DocStore, UnsavedDocStore
from ..errors import ErrorCode, TpError
from ..gitops import commit_plan as commit_plan_files
from ..gitops import require_repository
from ..options import Runtime, runtime
from ..reconcile import worksheet
from ..reconcile_apply import Applied, apply_moves, read_moves_file
from ..render.reconcile import worksheet_view
from .args import task_data

PLAN_COMMIT_MESSAGE = "chore(plan): reconcile orphans into milestones"

ApplyOption = Annotated[
    Path | None, typer.Option("--apply", help="Apply a moves file in one transaction.")
]
CommitPlanOption = Annotated[
    bool, typer.Option("--commit-plan", help="Commit .plan/ alone after applying.")
]
DryRunOption = Annotated[
    bool,
    typer.Option("--dry-run", help="Check the moves file and report what --apply would do."),
]


def reconcile_command(
    ctx: typer.Context,
    *,
    apply: ApplyOption = None,
    commit_plan: CommitPlanOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """List the open items that have no milestone, with hints and the milestones to choose from."""
    _check_flags(apply, commit_plan=commit_plan, dry_run=dry_run)
    rt = runtime(ctx)
    if apply is not None and dry_run:
        _dry_run(rt, apply)
        return
    if apply is not None:
        _apply(rt, apply, commit_plan=commit_plan)
        return
    tasks = {task.id: task for task in rt.store().load_tasks()}
    sheet = worksheet(tasks, rt.settings.require_parent)
    rt.emitter.ok(dataclasses.asdict(sheet), worksheet_view(sheet))


def _check_flags(apply: Path | None, *, commit_plan: bool, dry_run: bool) -> None:
    """Refuse `--commit-plan` or `--dry-run` without `--apply`, and the two together.

    Raises:
        TpError: `E_USAGE`, naming the flag to add or drop.
    """
    if commit_plan and apply is None:
        raise TpError(
            ErrorCode.E_USAGE,
            "--commit-plan commits what --apply changed",
            hint="pass --commit-plan with --apply",
        )
    if dry_run and apply is None:
        raise TpError(
            ErrorCode.E_USAGE,
            "--dry-run checks a moves file",
            hint="pass --dry-run with --apply FILE",
        )
    if dry_run and commit_plan:
        raise TpError(
            ErrorCode.E_USAGE,
            "--dry-run writes nothing, so there is no plan to commit",
            hint="drop --commit-plan, or drop --dry-run to apply",
        )


def _dry_run(rt: Runtime, path: Path) -> None:
    """Apply the moves file in a transaction that writes nothing, and report what it would do."""
    moves = read_moves_file(path)
    store = rt.store()
    docs = UnsavedDocStore(store.paths.docs, rt.settings.doc_prefix)
    with store.transaction(rt.settings.actor, write=False) as tx:
        applied = apply_moves(tx, moves, rt.prefixes(), docs)
    data = _applied_data(applied)
    data["dry_run"] = True
    view = Text.assemble("dry run: nothing was written\n", _applied_view(applied))
    rt.emitter.ok(data, view)


def _applied_data(applied: Applied) -> dict[str, object]:
    """Return the JSON of what was applied, or would be."""
    return {
        "created": [task_data(task) for task in applied.created],
        "moves": [dataclasses.asdict(move) for move in applied.moves],
        "remaining": applied.remaining,
    }


def _apply(rt: Runtime, path: Path, *, commit_plan: bool) -> None:
    """Apply the moves file in one transaction, optionally commit `.plan/`, and report."""
    moves = read_moves_file(path)
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    with store.transaction(rt.settings.actor) as tx:
        applied = apply_moves(tx, moves, rt.prefixes(), docs)
    data = _applied_data(applied)
    if commit_plan:
        root = rt.root()
        top = require_repository(root, subprocess.run)
        data["plan_commit"] = commit_plan_files(top, root, PLAN_COMMIT_MESSAGE)
    rt.emitter.ok(data, _applied_view(applied))


def _applied_view(applied: Applied) -> Text:
    """Return the short human report of what was applied."""
    lines = [f"created {task.id} {task.title}" for task in applied.created]
    lines.extend(f"moved {move.id} -> {move.milestone}" for move in applied.moves)
    left = ", ".join(applied.remaining) if applied.remaining else "none"
    lines.append(f"orphans remaining: {left}")
    return Text("\n".join(lines))
