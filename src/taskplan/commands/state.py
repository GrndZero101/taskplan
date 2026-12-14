"""Status commands: done, approve, verify, block, unblock, cancel, reopen, and note.

`tp task start` lives in `start.py`, with the branch and preflight it may run first.
"""

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.text import Text

from .. import actions, lifecycle
from ..actions import gate_policy
from ..changes import repository
from ..commits import trailer_line
from ..gate import (
    DoneOutcome,
    DoneRequest,
    GatePolicy,
    GateTools,
    VerifyOutcome,
    complete,
    verify_only,
)
from ..gitops import commit_plan, fill, plan_changed, require_repository
from ..graph import Problem
from ..models import Task, VerifyResult
from ..options import Runtime, expand_ids, runtime
from ..person_steps import missing_steps
from ..replacing import (
    cancelled_dependencies,
    check_replacements,
    move_dependents,
    open_dependents,
)
from ..store import Store
from ..terminal import at_terminal, needs_terminal
from ..waits import WaitReader, refuse_waiting
from .args import ReasonOption, TaskIdArg, moved, task_data, task_result
from .fold_plan import FoldReport, fold_into_head, fold_preconditions
from .next_up import next_up
from .warning_report import report_warnings

CommitOption = Annotated[str | None, typer.Option("--commit", help="Record this commit SHA.")]
CommitHeadOption = Annotated[bool, typer.Option("--commit-head", help="Record the SHA of HEAD.")]
SkipOption = Annotated[
    bool, typer.Option("--skip-verify", help="Close without running verify; needs --reason.")
]
ForceStartOption = Annotated[
    bool,
    typer.Option(
        "--force-start", help="Allow closing a todo task directly; a blocked task is still refused."
    ),
]
TimeoutOption = Annotated[
    float | None,
    typer.Option("--timeout", min=0.001, help="Verify timeout in seconds (default from config)."),
]
NoteArg = Annotated[str, typer.Argument(help="Note text.", show_default=False)]
NeedsDecisionOption = Annotated[
    bool,
    typer.Option(
        "--needs-decision",
        help="Blocked until the owner answers the task's open questions (`tp question ask` first).",
    ),
]
ResetRoundsOption = Annotated[
    bool,
    typer.Option("--reset-rounds", help="Set the fix-round count back to 0; a person only."),
]
CommitPlanOption = Annotated[
    bool,
    typer.Option(
        "--commit-plan", help="Then commit .plan/ alone, with plan_commit_template and the trailer."
    ),
]
FoldPlanOption = Annotated[
    bool,
    typer.Option(
        "--fold-plan",
        help="Then amend HEAD, the task's unpushed work commit with its trailer, to hold .plan/.",
    ),
]
ApproveNoteOption = Annotated[
    str | None, typer.Option("--note", help="Recorded with the approval.")
]


def _policy(rt: Runtime, timeout: float | None) -> GatePolicy:
    """Return the verify rules from settings, with a one-run timeout override."""
    return gate_policy(rt.settings, timeout)


def _commit_plan(rt: Runtime, task: Task) -> str:
    """Return the commit made of `.plan/` alone for `task`, with the project's message and trailer."""
    root = rt.root()
    top = require_repository(root, subprocess.run)
    subject = fill(rt.settings.plan_commit_template, task)
    message = f"{subject}\n\n{trailer_line(rt.settings.commit_trailer, task.id)}"
    return commit_plan(top, root, message)


def _uncommitted_plan_warnings(rt: Runtime, task: Task, *, committing: bool) -> list[Problem]:
    """Return `plan-uncommitted` when `.plan/` is left with changes git has not committed.

    Nothing when `--commit-plan` is about to commit it, outside git, or when git ignores `.plan/`.
    """
    if committing:
        return []
    root = rt.root()
    top = repository(root, subprocess.run)
    if top is None or not plan_changed(top, root):
        return []
    message = (
        f".plan/ holds uncommitted changes, {task.id}'s among them: commit .plan/ before the "
        "branch is merged; next time pass --fold-plan to fold it into the work commit, or "
        "--commit-plan to have tp commit it on its own"
    )
    return [Problem(code="plan-uncommitted", target=task.id, message=message)]


def _fold_checks(rt: Runtime, store: Store, request: DoneRequest, *, commit_plan: bool) -> Path:
    """Return the repository `--fold-plan` amends in, once its checks pass; before verify runs."""
    combined = bool(request.commit or request.commit_head or commit_plan)
    return fold_preconditions(rt, store.load_tasks(), request.task_id, combined=combined)


def _added_checkpoint_warnings(store: Store, outcome: DoneOutcome) -> list[Problem]:
    """Return the `no-steps` warning for the checkpoint `tp task done` added, if it added one."""
    added = outcome.follow_up.added_checkpoint
    if added is None:
        return []
    return missing_steps(task for task in store.load_tasks() if task.id == added)


def _done_provenance(task: Task, *, commit_head: bool) -> dict[str, object]:
    """Return what `tp task done` found for itself and recorded: HEAD's SHA, if asked, and the branch.

    A SHA given with `--commit` is the caller's own, so it is not echoed back.
    """
    found: dict[str, object] = {}
    if commit_head and task.commit:
        found["commit"] = task.commit
    if task.branch:
        found["branch"] = task.branch
    return found


def _done_result(rt: Runtime, outcome: DoneOutcome, *, commit_head: bool) -> dict[str, Any]:
    """Return `tp task done`'s JSON before warnings: its ack, or with --full the task as 0.9.0 wrote it."""
    task = outcome.task
    produced = outcome.extras()
    provenance = _done_provenance(task, commit_head=commit_head)
    whole = task_data(task) | produced
    return task_result(task, whole, full=rt.settings.full, **produced, **provenance)


def _verify_summary(result: VerifyResult) -> dict[str, object]:
    """Return `verify`: the exit code and seconds of the run `tp task verify` just made.

    Taken from the run, not the task: a closed task's result is not recorded.
    """
    return {"verify": {"exit_code": result.exit_code, "seconds": result.duration_s}}


def _verify_verb(outcome: VerifyOutcome) -> str:
    """Return what the human line says `tp task verify` did: passed, and whether it was recorded."""
    if outcome.recorded:
        return "verify passed"
    return f"verify passed, not recorded ({outcome.task.status})"


def done_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    commit: CommitOption = None,
    commit_head: CommitHeadOption = False,
    skip_verify: SkipOption = False,
    reason: ReasonOption = None,
    force_start: ForceStartOption = False,
    timeout: TimeoutOption = None,
    commit_plan_flag: CommitPlanOption = False,
    fold_plan: FoldPlanOption = False,
) -> None:
    """Run the task's verify command and, if it passes, mark the task done (exit 2 if it fails)."""
    rt = runtime(ctx)
    request = DoneRequest(
        task_id=task_id,
        commit=commit,
        commit_head=commit_head,
        skip_verify=skip_verify,
        reason=reason,
        force_start=force_start,
    )
    store = rt.store()
    reader = WaitReader()
    refuse_waiting(store.load_tasks(), task_id, reader)
    top = _fold_checks(rt, store, request, commit_plan=commit_plan_flag) if fold_plan else None
    tools = GateTools(reader=reader)
    outcome = complete(store, rt.settings.actor, request, _policy(rt, timeout), tools)
    task = outcome.task
    fold = fold_into_head(rt, task, top) if top is not None else FoldReport()
    warnings = [
        *outcome.follow_up.warnings,
        *_added_checkpoint_warnings(store, outcome),
        *_uncommitted_plan_warnings(rt, task, committing=commit_plan_flag or fold_plan),
        *fold.warnings,
    ]
    data = report_warnings(_done_result(rt, outcome, commit_head=commit_head), warnings)
    if commit_plan_flag:
        data["plan_commit"] = _commit_plan(rt, task)
    if fold.folded_into:
        data["folded_into"] = fold.folded_into
    _emit_closed(rt, task, data, moved(task))


def _emit_closed(rt: Runtime, task: Task, data: dict[str, Any], text: Text) -> None:
    """Write a close's output, naming the task `tp task next` would print now.

    The ack gains `next`, and `waiting` when it is null; `--full`, 0.9.0's output, gains neither.
    A person reads one more line when there is a next task; `--quiet` writes the id alone.
    """
    following = next_up(rt.store(), rt.settings.require_parent)
    shown = data if rt.settings.full else data | following.extras()
    line = following.line()
    if line is not None:
        text = text.copy()
        text.append(f"\n{line}")
    rt.emitter.ok(shown, text, brief=task.id)


def approve_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    note: ApproveNoteOption = None,
    timeout: TimeoutOption = None,
    commit_plan_flag: CommitPlanOption = False,
) -> None:
    """Close a checkpoint as a person: run its verify command, if any, and record the approval."""
    rt = runtime(ctx)
    request = actions.Approve(rt.settings.project, task_id, note=note)
    task = actions.approve(rt, request, timeout=timeout)
    warnings = _uncommitted_plan_warnings(rt, task, committing=commit_plan_flag)
    shown = task_result(task, task_data(task), full=rt.settings.full)
    data = report_warnings(shown, warnings)
    if commit_plan_flag:
        data["plan_commit"] = _commit_plan(rt, task)
    _emit_closed(rt, task, data, moved(task, "approved"))


def verify_command(
    ctx: typer.Context, task_id: TaskIdArg, *, timeout: TimeoutOption = None
) -> None:
    """Run the task's verify command without changing its status (exit 2 if it fails).

    An open task records the result; a done or cancelled one is only checked: nothing is
    written.
    """
    rt = runtime(ctx)
    outcome = verify_only(rt.store(), rt.settings.actor, task_id, _policy(rt, timeout))
    task = outcome.task
    produced = outcome.extras()
    whole = task_data(task) | produced
    summary = _verify_summary(outcome.result)
    data = task_result(task, whole, full=rt.settings.full, **produced, **summary)
    rt.emitter.ok(data, moved(task, _verify_verb(outcome)), brief=task.id)


def block_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    reason: ReasonOption = None,
    needs_decision: NeedsDecisionOption = False,
) -> None:
    """Move a task to blocked; --reason is required."""
    rt = runtime(ctx)
    with rt.store().transaction(rt.settings.actor) as tx:
        task = lifecycle.block(tx, task_id, reason, needs_decision=needs_decision)
    data = task_result(task, task_data(task), full=rt.settings.full)
    rt.emitter.ok(data, moved(task), brief=task.id)


def unblock_command(
    ctx: typer.Context, task_id: TaskIdArg, *, reset_rounds: ResetRoundsOption = False
) -> None:
    """Move a blocked task back to todo; its fix-round count is kept unless reset."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    if reset_rounds and not at_terminal(required=rt.settings.approve_requires_tty):
        action = "`tp task unblock --reset-rounds` of"
        raise needs_terminal(action, task_id)
    if reset_rounds:
        with rt.store().transaction(rt.settings.actor) as tx:
            task = lifecycle.unblock(tx, task_id, reset_rounds=reset_rounds)
    else:
        task = actions.unblock(rt, actions.Unblock(rt.settings.project, task_id))
    data = task_result(task, task_data(task), full=rt.settings.full)
    rt.emitter.ok(data, moved(task), brief=task.id)


ReplacedByOption = Annotated[
    list[str] | None,
    typer.Option(
        "--replaced-by",
        help="The task(s) the work moved to; dependents move onto them.",
        callback=expand_ids,
    ),
]


def cancel_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    reason: ReasonOption = None,
    replaced_by: ReplacedByOption = None,
) -> None:
    """Move a task to cancelled; --reason is required. --replaced-by moves its dependents."""
    rt = runtime(ctx)
    replacements = replaced_by or []
    with rt.store().transaction(rt.settings.actor) as tx:
        person = at_terminal(required=rt.settings.approve_requires_tty)
        check_replacements(task_id, replacements, tx.tasks)
        if replacements:
            task = lifecycle.cancel_replaced(tx, task_id, reason, replacements, at_terminal=person)
        else:
            task = lifecycle.cancel(tx, task_id, reason, at_terminal=person)
        moved_ids = (
            move_dependents(tx, task_id, replacements, task.updated_at) if replacements else None
        )
        dependents = open_dependents(task_id, tx.tasks)
        warnings = cancelled_dependencies(tx.tasks, only=task_id)
    produced: dict[str, object] = {}
    if moved_ids is not None:
        produced["moved_dependents"] = moved_ids
    if dependents:
        produced["dependents"] = dependents
    data = task_result(task, task_data(task) | produced, full=rt.settings.full, **produced)
    rt.emitter.ok(
        report_warnings(data, warnings), _cancel_text(task, tx.tasks, moved_ids), brief=task.id
    )


def _cancel_text(task: Task, tasks: Mapping[str, Task], moved_ids: list[str] | None) -> Text:
    """Return the confirmation, with one line per dependent moved onto the replacements."""
    text = moved(task)
    for dependent_id in moved_ids or []:
        deps = ", ".join(tasks[dependent_id].depends_on) or "nothing"
        text.append(f"\n{dependent_id} now depends on {deps}")
    return text


def reopen_command(ctx: typer.Context, task_id: TaskIdArg, *, reason: ReasonOption = None) -> None:
    """Move a done task back to todo; --reason is required."""
    rt = runtime(ctx)
    with rt.store().transaction(rt.settings.actor) as tx:
        person = at_terminal(required=rt.settings.approve_requires_tty)
        task = lifecycle.reopen(tx, task_id, reason, at_terminal=person)
    data = task_result(task, task_data(task), full=rt.settings.full)
    rt.emitter.ok(data, moved(task, "reopened"), brief=task.id)


def note_command(ctx: typer.Context, task_id: TaskIdArg, text: NoteArg) -> None:
    """Append a timestamped note to a task."""
    rt = runtime(ctx)
    task = actions.add_note(rt, actions.AddNote(rt.settings.project, task_id, text))
    data = task_result(task, task_data(task), full=rt.settings.full)
    rt.emitter.ok(data, moved(task, "noted"), brief=task.id)
