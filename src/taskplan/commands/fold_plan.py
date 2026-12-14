"""`tp task done ID --fold-plan`: the command's side of folding `.plan/` into the work commit.

`fold_preconditions` runs before the verify gate: it refuses `--fold-plan` beside another commit
flag, and for a milestone or a checkpoint, which have no work commit, then runs the git checks
(`fold.check_foldable`). `fold_into_head` runs after the task closes: it amends HEAD
(`fold.fold_plan`) and turns a refusal from git into the `plan-uncommitted` warning, since the
close itself stands.
"""

import dataclasses
import subprocess
from collections.abc import Iterable
from pathlib import Path

from ..errors import ErrorCode, TpError, task_not_found
from ..fold import FoldTarget, check_foldable, fold_plan
from ..gitinfo import Runner
from ..graph import Problem
from ..models import Kind, Task
from ..options import Runtime

NO_WORK_COMMIT = frozenset({Kind.milestone, Kind.checkpoint})


@dataclasses.dataclass(frozen=True)
class FoldReport:
    """What `--fold-plan` adds to `tp task done`'s output: the amended commit, or a warning."""

    folded_into: str | None = None
    warnings: list[Problem] = dataclasses.field(default_factory=list)


def _closing_command(task: Task) -> str:
    """Return the command that closes `task` and commits `.plan/` on its own."""
    verb = "approve" if task.kind is Kind.checkpoint else "done"
    return f"tp task {verb} {task.id} --commit-plan"


def _find(tasks: Iterable[Task], task_id: str) -> Task:
    """Return the task `task_id`, or raise `E_NOT_FOUND`.

    Raises:
        TpError: `E_NOT_FOUND` when no task has the id.
    """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it's TpError
    for task in tasks:
        if task.id == task_id:
            return task
    raise task_not_found(task_id)


def fold_preconditions(
    rt: Runtime,
    tasks: Iterable[Task],
    task_id: str,
    *,
    combined: bool,
    run: Runner = subprocess.run,
) -> Path:
    """Return the repository whose HEAD `--fold-plan` will amend, or refuse before verify runs.

    Args:
        rt: The command's runtime: settings and the store's root.
        tasks: Every task in the store.
        task_id: The task being closed.
        combined: Whether `--commit`, `--commit-head` or `--commit-plan` was passed too.
        run: Runs git; replaced in tests.

    Returns:
        The repository's top-level directory.

    Raises:
        TpError: `E_USAGE` beside another commit flag, for a milestone or a checkpoint, or when
            a git check fails; `E_NOT_FOUND` when no task has the id.
    """
    if combined:
        raise TpError(
            ErrorCode.E_USAGE,
            "--fold-plan cannot be combined with --commit, --commit-head or --commit-plan",
            hint="pass --fold-plan alone: the task's commit is found again through its trailer",
        )
    task = _find(tasks, task_id)
    if task.kind in NO_WORK_COMMIT:
        raise TpError(
            ErrorCode.E_USAGE,
            f"--fold-plan refused: {task.id} is a {task.kind}, which has no work commit",
            details={"id": task.id},
            hint=f"`{_closing_command(task)}` commits .plan/ on its own",
        )
    target = FoldTarget(task.id, rt.settings.commit_trailer, rt.settings.main_ref)
    return check_foldable(rt.root(), target, run)


def fold_into_head(rt: Runtime, task: Task, top: Path, run: Runner = subprocess.run) -> FoldReport:
    """Amend HEAD to carry `.plan/`; return the amended commit, or the warning saying why not.

    Args:
        rt: The command's runtime: the store's root.
        task: The task just closed.
        top: The repository's top-level directory, from `fold_preconditions`.
        run: Runs git; replaced in tests.

    Returns:
        The amended commit's SHA, or a `plan-uncommitted` warning when git refused the amend.
    """
    folded = fold_plan(top, rt.root(), run)
    if folded.failure is None:
        return FoldReport(folded_into=folded.sha)
    message = (
        f"{task.id} is done, but {folded.failure}; .plan/ is staged: fix the cause, then run "
        "`git commit --amend --no-edit` before the branch is merged"
    )
    warning = Problem(code="plan-uncommitted", target=task.id, message=message)
    return FoldReport(warnings=[warning])
