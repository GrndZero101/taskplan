"""`tp task start`: move a task to doing, optionally on a new branch and after the preflight.

`claim` does the work, for `tp task start` and for `tp task next --start` alike. Flow with every option on:

1. the task is checked as `tp task start` would (`lifecycle.check_start`), so nothing is made for a
   task that cannot start;
2. with `--branch`, the working tree must be clean outside `.plan/`; the branch is cut from
   `branch_template` and checked out (`_cut_branch`);
3. with `preflight_on_start = true`, the preflight runs: all of it, or with `--branch` all but the
   clean-tree check already made, so `not-main` sees the new branch;
4. the task moves to doing.

A failure at 2 or 3 refuses with `E_PREFLIGHT` or `E_CONFLICT` (a branch that exists), and the
task stays as it was; a branch made at 2 stays, and the output of the refusal names it.
"""

import dataclasses
import subprocess
from typing import Annotated, Any

import typer

from .. import lifecycle
from ..errors import task_not_found
from ..gitops import branch_name, create_branch, require_repository
from ..models import Task
from ..options import Runtime, runtime
from ..parents import refuse_unreconciled
from ..preflight import Check, clean_tree_check, preflight_failure, run_preflight
from ..store import Store
from ..waits import WaitReader, refuse_waiting
from .args import TaskIdArg, moved, task_data, task_result
from .preflight import preflight_policy

ForceOption = Annotated[
    bool, typer.Option("--force", help="Start even if dependencies are unfinished.")
]
BranchOption = Annotated[
    bool,
    typer.Option(
        "--branch", help="On a clean tree, create and switch to a branch from branch_template."
    ),
]


@dataclasses.dataclass(frozen=True)
class Prepared:
    """What ran before the task started: the branch made, and the preflight's checks."""

    branch: str | None = None
    checks: list[Check] = dataclasses.field(default_factory=list)


def _cut_branch(rt: Runtime, store: Store, task_id: str) -> str:
    """Return the task's branch name, created and checked out after refusing a dirty tree."""
    root = store.paths.root
    top = require_repository(root, subprocess.run)
    clean = clean_tree_check(top, root, subprocess.run)
    failure = preflight_failure([clean])
    if failure is not None:
        raise failure
    task = next(task for task in store.load_tasks() if task.id == task_id)
    name = branch_name(rt.settings.branch_template, task)
    create_branch(top, name)
    return name


def _prepare(  # ruff: ignore[too-many-parameters]
    rt: Runtime, store: Store, task_id: str, *, force: bool, branch: bool, reader: WaitReader
) -> Prepared:
    """Check the task can start, then cut its branch and run the preflight, as asked.

    Returns:
        The branch created and the preflight checks run, empty when neither was asked for.

    Raises:
        TpError: `E_NOT_FOUND` when `task_id` names no task, or a start check or the preflight
            fails.
    """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it raises TpError
    on_start = rt.settings.preflight_on_start
    if not (branch or on_start):
        return Prepared()
    store.ensure_writable()
    tasks = {task.id: task for task in store.load_tasks()}
    task = tasks.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    lifecycle.check_start(task, tasks, force=force, reader=reader)
    made = _cut_branch(rt, store, task_id) if branch else None
    if not on_start:
        return Prepared(branch=made)
    checks = run_preflight(store.paths, preflight_policy(rt), include_clean=not branch)
    failure = preflight_failure(checks)
    if failure is not None:
        if made:
            failure.details["branch_created"] = made
        raise failure
    return Prepared(branch=made, checks=checks)


@dataclasses.dataclass(frozen=True)
class Claimed:
    """A task `claim` moved to doing, and what it produced on the way: a branch, the preflight."""

    task: Task
    produced: dict[str, object]

    def whole(self) -> dict[str, Any]:
        """Return the task and what was produced, as `tp task start --full` writes them.

        Returns:
            The whole task, then `branch_created` and `preflight` when there are any.
        """
        return task_data(self.task) | self.produced


def claim(rt: Runtime, task_id: str, *, force: bool = False, branch: bool = False) -> Claimed:
    """Move a task to doing as `tp task start` does, refusing what it refuses; `tp task next --start` too.

    Args:
        rt: The command's runtime.
        task_id: The task to start.
        force: Start even if dependencies are unfinished.
        branch: First cut the task's branch, on a clean tree.

    Returns:
        The task, now doing, and the branch made and preflight checks run.

    Raises:
        TpError: `E_UNRECONCILED`, `E_DEPS_NOT_DONE`, `E_TRANSITION`, `E_NOT_FOUND`,
            `E_PREFLIGHT` or `E_CONFLICT`, as `tp task start` refuses; the task is left as it was.
    """  # noqa: DOC502 - raised by the checks this calls
    store = rt.store()
    reader = WaitReader()
    tasks = {task.id: task for task in store.load_tasks()}
    refuse_unreconciled(tasks, rt.settings.require_parent)
    refuse_waiting(store.load_tasks(), task_id, reader, force=force)
    prepared = _prepare(rt, store, task_id, force=force, branch=branch, reader=reader)
    with store.transaction(rt.settings.actor) as tx:
        task = lifecycle.start(tx, task_id, force=force, reader=reader)
    produced: dict[str, object] = {}
    if prepared.branch:
        produced["branch_created"] = prepared.branch
    if prepared.checks:
        produced["preflight"] = [dataclasses.asdict(check) for check in prepared.checks]
    return Claimed(task=task, produced=produced)


def start_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    force: ForceOption = False,
    branch: BranchOption = False,
) -> None:
    """Move a todo or blocked task to doing; --branch first cuts its branch on a clean tree."""
    rt = runtime(ctx)
    claimed = claim(rt, task_id, force=force, branch=branch)
    task = claimed.task
    data = task_result(task, claimed.whole(), full=rt.settings.full, **claimed.produced)
    rt.emitter.ok(data, moved(task), brief=task.id)
