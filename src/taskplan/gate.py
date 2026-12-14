"""The verify gate: `tp task done` closes a task only when its verify command passes.

Flow of `complete` (`tp task done`):

1. `_check_request` rejects contradictory flags, or a skip when skipping is disabled.
2. Under the lock, `_precheck` checks the status (starting a todo task when `--force-start`;
   a todo milestone closes as it is), the dependencies, a milestone's children, and whether a
   verify command is required. It returns the command to run, or None. Unless it had to start
   the task, it writes nothing, so the store a verify command sees is the one `tp task done` found.
3. Outside the lock, the path rules are applied to the task's changed files
   (`pathgate.check_paths`): a protected change refuses the close, and `tag` rules give the tags
   to add. The sign-offs the task's tags need, counting those, must each be a current pass
   (`signoffs.unmet_roles`); otherwise the implied tags are recorded and the close is refused
   with `E_SIGNOFF_MISSING`. Then the lock stays released while the command runs (`verify.run_verify`), so a slow test suite does not
   block other `tp` commands. HEAD is read first when `--commit-head` was given, and the branch
   checked out always, when there is one: a squashed branch's SHA never reaches `main`, but its
   name says where the work was done (`commits.py` finds where it landed).
4. Under the lock again, `_finish` records `last_verify` whatever the result, and on a pass moves
   the task to done. What it records of the output follows `verify_output`
   (`verify_output.keep`); in the private modes the transaction redacts tails from its events. A
   failure is raised as `E_VERIFY_FAILED`, with the full output tail, only after that write
   commits. A failure, like a failed sign-off in step 3, also counts a fix round (`rounds.py`),
   which at `max_rounds` blocks the task in the same write; the error's details then say
   `"blocked": true`.

`verify_only` (`tp task verify`) runs the command and records the result, without the status change:
`_verify_target` finds the task and its command, `_run` runs it, and `_record_verify` writes
`last_verify` under the lock. A done or cancelled task is only checked: the result is returned
with `recorded` False and nothing is written, so re-checking a finished task leaves the store
clean. A failure raises `E_VERIFY_FAILED` either way, after any write.
`complete` returns a `DoneOutcome`: the task, and what the path rules found, for the output.
When a tag the path rules implied needs a checkpoint after it (`sensitive.after_close`), the
closing transaction adds that checkpoint, or the outcome carries a `missing-checkpoint` warning.

`tp task approve` is `complete` with `DoneRequest.approve` set: the only way a checkpoint closes. Its
verify command, if any, is a precondition check; the closed checkpoint carries an `approval`.
"""

import dataclasses
import os
import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from .decisions import delegated_refusal
from .errors import ErrorCode, TpError, task_not_found
from .gitinfo import Runner, current_branch, head_sha
from .lifecycle import start
from .models import CLOSED, Approval, Kind, Note, Owner, Status, Task, VerifyResult, utc_now
from .parents import is_inbox
from .parked import is_parked_milestone
from .pathgate import PathOutcome, check_paths
from .pathrules import PathRule
from .refusal import children_refusal, deps_refusal
from .rounds import failed_round
from .sensitive import CheckpointPolicy, FollowUp, after_close
from .signoffs import SignoffRule, StaleCheck, missing_signoffs, unmet_roles
from .store import Store, Transaction
from .transitions import (
    allowed_targets,
    check_transition,
    effective_owner,
    open_children,
    open_dependencies,
)
from .verify import run_verify, verify_env
from .verify_output import OutputMode, keep, redactor
from .waits import WaitReader

SKIPPED_TAG = "verify-skipped"


@dataclasses.dataclass(frozen=True)
class GatePolicy:
    """The project's verify rules, from settings."""

    require_verify: bool = True
    allow_skip_verify: bool = True
    timeout: float = 600.0
    shell: str = "bash"
    output: OutputMode = OutputMode.store
    path_rules: tuple[PathRule, ...] = ()
    main_ref: str = "main"
    signoff_rules: tuple[SignoffRule, ...] = ()
    max_rounds: int = 0
    checkpoints: CheckpointPolicy = dataclasses.field(default_factory=CheckpointPolicy)


@dataclasses.dataclass(frozen=True)
class DoneRequest:
    """What `tp task done` was asked to do."""

    task_id: str
    commit: str | None = None
    commit_head: bool = False
    skip_verify: bool = False
    reason: str | None = None
    force_start: bool = False
    approve: bool = False
    note: str | None = None
    git_user: str | None = None


@dataclasses.dataclass(frozen=True)
class GateTools:
    """The gate's side effects, injectable so a test can pin each one."""

    run: Callable[..., VerifyResult] = run_verify
    head: Callable[[Path], str] = head_sha
    branch: Callable[[Path], str | None] = current_branch
    now: Callable[[], datetime] = utc_now
    environ: Mapping[str, str] = dataclasses.field(default_factory=os.environ.copy)
    # Resolves waits on other projects, for the frontier of a refusal over dependencies.
    reader: WaitReader | None = None
    git: Runner = subprocess.run


@dataclasses.dataclass(frozen=True)
class GateRun:
    """One `tp task done`: the store, who runs it, the project's rules and the side effects."""

    store: Store
    actor: str
    policy: GatePolicy
    tools: GateTools


def _check_request(request: DoneRequest, policy: GatePolicy) -> None:
    """Reject `--commit` with `--commit-head`, and a skip without a reason or when disabled.

    Raises:
        TpError: `E_USAGE` for both commit flags, or a skip without `--reason`;
            `E_SKIP_DISABLED` when the project turns skipping off.
    """
    if request.commit and request.commit_head:
        raise TpError(ErrorCode.E_USAGE, "pass --commit SHA or --commit-head, not both")
    if not request.skip_verify:
        return
    if not (request.reason or "").strip():
        raise TpError(
            ErrorCode.E_USAGE, "--skip-verify needs --reason", hint='--skip-verify --reason "why"'
        )
    if not policy.allow_skip_verify:
        raise TpError(
            ErrorCode.E_SKIP_DISABLED,
            "skipping verification is disabled for this project",
            hint="make the verify command pass; allow_skip_verify = false in .plan/config.toml",
        )


def can_close(task: Task) -> bool:
    """Return True when `task` may move to done from its status: doing, or a todo milestone.

    Args:
        task: The task to close.

    Returns:
        Whether `done` is an allowed next status.
    """
    return Status.done in allowed_targets(task)


def requires_verify(task: Task, policy: GatePolicy) -> bool:
    """Return True when `task` may not be closed without a verify command.

    A chore, a checkpoint, the Inbox, the Parked milestone and any task the owner does by hand
    are exempt.

    Args:
        task: The task to close.
        policy: The project's gate rules.

    Returns:
        Whether closing needs a verify command.
    """
    if task.kind in {Kind.chore, Kind.checkpoint} or effective_owner(task) is Owner.human:
        return False
    if is_inbox(task) or is_parked_milestone(task):
        return False
    return policy.require_verify


def _check_ready_to_close(
    task: Task, tasks: Mapping[str, Task], reader: WaitReader | None = None
) -> None:
    """Raise unless every dependency is done and, for a milestone, every child is closed.

    Raises:
        TpError: `E_DEPS_NOT_DONE` while a dependency is open; `E_CHILDREN_OPEN` while a
            milestone's child is open.
    """  # noqa: DOC501, DOC502 - ruff reads `raise deps_refusal(...)` as a class; it raises TpError
    pending = open_dependencies(task, tasks)
    if pending:
        raise deps_refusal(task, pending, tasks, "finish the dependencies first", reader=reader)
    children = open_children(task, tasks)
    if children:
        raise children_refusal(task, children)


def _precheck(
    tx: Transaction, request: DoneRequest, policy: GatePolicy, tools: GateTools
) -> tuple[Task, str | None]:
    """Return the task and the verify command to run (or None), once it may be closed.

    Raises:
        TpError: `E_NO_VERIFY` when the project requires a verify command and the task has none;
            `E_OPEN_DECISION` while a decision handed to the agent is unsettled.
    """
    task = tx.get(request.task_id)
    if request.force_start and task.status is Status.todo and not can_close(task):
        task = start(tx, task.id, now=tools.now, reader=tools.reader)
    check_transition(task, Status.done, via_approve=request.approve)
    undecided = delegated_refusal(task)
    if undecided is not None:
        raise undecided
    _check_ready_to_close(task, tx.tasks, tools.reader)
    if request.skip_verify:
        return task, None
    if task.verify:
        return task, task.verify
    if requires_verify(task, policy):
        raise TpError(
            ErrorCode.E_NO_VERIFY,
            f"{task.id} has no verify command, and this project requires one for a {task.kind}",
            details={"id": task.id},
            hint='add one with `tp task edit ID --verify "CMD"`, or set require_verify = false',
        )
    return task, None


def _run(
    command: str, task_id: str, root: Path, policy: GatePolicy, tools: GateTools
) -> VerifyResult:
    """Return the result of running a verify command for `task_id` from the repo root."""
    return tools.run(
        command,
        cwd=root,
        timeout=policy.timeout,
        env=verify_env(task_id, tools.environ),
        shell=policy.shell,
        now=tools.now,
    )


def _failure(task_id: str, result: VerifyResult, *, blocked: bool = False) -> TpError:
    """Return the `E_VERIFY_FAILED` error for a failed run, with its output tail.

    `blocked` says the failure used up the task's last fix round and blocked it.
    """
    reason = (
        f"timed out after {result.duration_s:g}s"
        if result.timed_out
        else f"exited {result.exit_code}"
    )
    return TpError(
        ErrorCode.E_VERIFY_FAILED,
        f"verify for {task_id} failed: {reason}",
        details={
            "id": task_id,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "duration_s": result.duration_s,
            "output_tail": result.output_tail,
            **({"blocked": True} if blocked else {}),
        },
        hint=(
            f"the task is blocked after too many failed rounds; `tp task unblock {task_id}` to retry"
            if blocked
            else "fix the failure and run `tp task done` again; the output tail is in details"
        ),
    )


@dataclasses.dataclass(frozen=True)
class Provenance:
    """Where `tp task done` ran: the commit to record, the branch checked out, the tags implied."""

    commit: str | None = None
    branch: str | None = None
    implied_tags: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class DoneOutcome:
    """What `tp task done` did: the task as recorded, and what the path rules found, if they ran."""

    task: Task
    paths: PathOutcome | None = None
    follow_up: FollowUp = dataclasses.field(default_factory=FollowUp)

    def extras(self) -> dict[str, object]:
        """Return what `tp task done` adds to the task in its JSON output, warnings aside.

        Returns:
            `path_rules` when the path rules were skipped, else `implied_tags`; plus
            `added_checkpoint` when closing added one.
        """
        extra: dict[str, object] = {}
        if self.paths is not None and self.paths.skipped:
            extra["path_rules"] = self.paths.skipped
        elif self.paths is not None:
            extra["implied_tags"] = self.paths.implied_tags
        if self.follow_up.added_checkpoint:
            extra["added_checkpoint"] = self.follow_up.added_checkpoint
        return extra


def _done_changes(
    tx: Transaction, task: Task, request: DoneRequest, where: Provenance, stamp: datetime
) -> dict[str, object]:
    """Return the field changes that close `task`: implied tags, a skip's tag and note, approval."""
    changes: dict[str, object] = {"status": Status.done, "done_at": stamp, "updated_at": stamp}
    if task.focus:
        changes["focus"] = False
    tags = [*task.tags, *(tag for tag in where.implied_tags if tag not in task.tags)]
    if request.skip_verify and SKIPPED_TAG not in tags:
        tags.append(SKIPPED_TAG)
    if tags != task.tags:
        changes["tags"] = tags
    if where.commit:
        changes["commit"] = where.commit
    if where.branch:
        changes["branch"] = where.branch
    if request.approve:
        note = (request.note or "").strip() or None
        changes["approval"] = Approval(
            ts=stamp, actor=tx.actor, git_user=request.git_user, note=note
        )
    if request.skip_verify:
        changes["notes"] = [*task.notes, Note(ts=stamp, text=f"verify skipped: {request.reason}")]
    return changes


def _finish(
    tx: Transaction,
    request: DoneRequest,
    result: VerifyResult | None,
    where: Provenance,
    run: GateRun,
) -> Task:
    """Return the task after recording the verify result and, if it passed, closing it.

    Raises:
        TpError: `E_CONFLICT` when the task can no longer be closed after its verify ran.
    """
    task = tx.get(request.task_id)
    if not can_close(task):
        raise TpError(
            ErrorCode.E_CONFLICT,
            f"{task.id} changed to {task.status} while its verify command ran",
            hint="check `tp task show ID` and retry",
        )
    stamp = run.tools.now()
    if result is not None and not result.passed:
        changes: dict[str, object] = {"last_verify": result, "updated_at": stamp}
        if not request.approve:
            changes |= failed_round(task, run.policy.max_rounds, stamp)
        failed = task.updated(changes)
        tx.replace(failed, "verify")
        return failed
    closing = _done_changes(tx, task, request, where, stamp)
    if result is not None:
        closing["last_verify"] = result
    closed = task.updated(closing)
    tx.replace(closed, "done")
    return closed


def _record_refusal(run: GateRun, task_id: str, tags: tuple[str, ...], *, failed: bool) -> Task:
    """Return the task after recording what a refused close found.

    That is the implied `tags`, and a failed round if `failed`.
    """
    now = run.tools.now
    with run.store.transaction(run.actor, now) as tx:
        task = tx.get(task_id)
        stamp = now()
        changes: dict[str, object] = {}
        missing = [tag for tag in tags if tag not in task.tags]
        if missing:
            changes |= {"tags": [*task.tags, *missing], "updated_at": stamp}
        if failed:
            changes |= failed_round(task, run.policy.max_rounds, stamp)
        if not changes:
            return task
        updated = task.updated(changes)
        tx.replace(updated, "signoff-refused")
        return updated


def _check_signoffs(run: GateRun, task: Task, implied: tuple[str, ...]) -> None:
    """Refuse the close while a sign-off the task's tags need is missing, failed or stale."""
    stale = StaleCheck(root=run.store.paths.root, run=run.tools.git)
    unmet = unmet_roles(task, implied, run.policy.signoff_rules, stale)
    if not unmet:
        return
    failed = any(state.state == "failed" for state in unmet)
    recorded = _record_refusal(run, task.id, implied, failed=failed)
    error = missing_signoffs(task, unmet)
    if recorded.status is Status.blocked:
        error.details["blocked"] = True
    raise error


def _close(
    run: GateRun, request: DoneRequest, result: VerifyResult | None, where: Provenance
) -> tuple[Task, FollowUp]:
    """Return the task and its follow-up after recording the result and closing if it passed."""
    policy = run.policy
    kept = keep(result, policy.output, run.store.paths, request.task_id) if result else None
    follow_up = FollowUp()
    with run.store.transaction(run.actor, run.tools.now, redactor(policy.output)) as tx:
        task = _finish(tx, request, kept, where, run)
        if task.status is Status.done:
            follow_up = after_close(tx, task, where.implied_tags, policy.checkpoints, run.tools.now)
    return task, follow_up


def complete(
    store: Store,
    actor: str,
    request: DoneRequest,
    policy: GatePolicy,
    tools: GateTools | None = None,
) -> DoneOutcome:
    """Run the verify gate for `request` and close the task; raise `E_VERIFY_FAILED` on failure.

    Args:
        store: The store holding the task.
        actor: Who runs `tp task done`.
        request: What was asked: the task, commit flags, skip and approval.
        policy: The project's gate rules.
        tools: The gate's side effects; defaults to the real ones.

    Returns:
        The closed task, what the path rules found, and the follow-up closing added.

    Raises:
        TpError: `E_VERIFY_FAILED` when the verify command fails or times out.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _failure(...)` as a class; it raises TpError
    tools = tools or GateTools()
    _check_request(request, policy)
    with store.transaction(actor, tools.now) as tx:
        found, command = _precheck(tx, request, policy, tools)
    root = store.paths.root
    paths = check_paths(found, policy.path_rules, root, policy.main_ref, tools.git)
    commit = request.commit or (tools.head(root) if request.commit_head else None)
    implied = tuple(paths.implied_tags) if paths is not None else ()
    run = GateRun(store, actor, policy, tools)
    _check_signoffs(run, found, implied)
    where = Provenance(commit=commit, branch=tools.branch(root), implied_tags=implied)
    result = _run(command, request.task_id, root, policy, tools) if command else None
    task, follow_up = _close(run, request, result, where)
    if result is not None and not result.passed:
        raise _failure(request.task_id, result, blocked=task.status is Status.blocked)
    return DoneOutcome(task=task, paths=paths, follow_up=follow_up)


@dataclasses.dataclass(frozen=True)
class VerifyOutcome:
    """What `tp task verify` did: the task as stored, the run itself, and whether it was recorded."""

    task: Task
    result: VerifyResult
    recorded: bool

    def extras(self) -> dict[str, object]:
        """Return what `tp task verify` adds to the task in its JSON output.

        Returns:
            `recorded: false` when the task was closed and nothing was written; else nothing,
            since an open task records its result as 0.9.0 did.
        """
        return {} if self.recorded else {"recorded": False}


def _verify_target(store: Store, task_id: str) -> tuple[Task, str]:
    """Return the task `tp task verify` runs and its verify command.

    Raises:
        TpError: `E_NO_VERIFY` when the task has no verify command.
    """  # noqa: DOC501 - ruff reads `raise task_not_found(...)` as a class; it's TpError
    found = {task.id: task for task in store.load_tasks()}
    task = found.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    if not task.verify:
        raise TpError(
            ErrorCode.E_NO_VERIFY,
            f"{task.id} has no verify command",
            details={"id": task.id},
            hint='add one with `tp task edit ID --verify "CMD"`',
        )
    return task, task.verify


def _unrecorded_failure(task: Task, result: VerifyResult) -> TpError:
    """Return `E_VERIFY_FAILED` for a closed task's run, saying the result was not recorded."""
    error = _failure(task.id, result)
    error.details["recorded"] = False
    error.hint = f"{task.id} is {task.status}, so the result was not recorded"
    return error


def _record_verify(run: GateRun, task_id: str, result: VerifyResult) -> VerifyOutcome:
    """Return the outcome of recording `result` as the task's `last_verify`.

    A task closed while its command ran is left as it is, unrecorded. The local output file of
    `verify_output = "local"` is written only when the result is recorded.
    """
    output = run.policy.output
    with run.store.transaction(run.actor, run.tools.now, redactor(output)) as tx:
        current = tx.get(task_id)
        if current.status in CLOSED:
            return VerifyOutcome(task=current, result=result, recorded=False)
        kept = keep(result, output, run.store.paths, task_id)
        recorded = current.updated({"last_verify": kept, "updated_at": run.tools.now()})
        tx.replace(recorded, "verify")
    return VerifyOutcome(task=recorded, result=result, recorded=True)


def verify_only(
    store: Store, actor: str, task_id: str, policy: GatePolicy, tools: GateTools | None = None
) -> VerifyOutcome:
    """Run a task's verify command and, for an open task, record the result.

    An open task's status does not change; its `last_verify` is recorded, as in 0.9.0. A done or
    cancelled task is only checked: nothing is written, not even the local output file, and the
    store need not be writable.

    Args:
        store: The store holding the task.
        actor: Who runs the verify.
        task_id: The task whose verify command runs.
        policy: The project's gate rules.
        tools: The gate's side effects; defaults to the real ones.

    Returns:
        The task as stored afterwards, the run's result, and whether it was recorded.

    Raises:
        TpError: `E_NOT_FOUND` when no task has the id; `E_NO_VERIFY` when it has no verify
            command; `E_VERIFY_FAILED` when the command fails.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _failure(...)` as a class; it's TpError
    tools = tools or GateTools()
    task, command = _verify_target(store, task_id)
    closed = task.status in CLOSED
    if not closed:
        store.ensure_writable()
    result = _run(command, task_id, store.paths.root, policy, tools)
    if closed:
        outcome = VerifyOutcome(task=task, result=result, recorded=False)
    else:
        outcome = _record_verify(GateRun(store, actor, policy, tools), task_id, result)
    if result.passed:
        return outcome
    if outcome.recorded:
        raise _failure(task_id, result)
    raise _unrecorded_failure(outcome.task, result)
