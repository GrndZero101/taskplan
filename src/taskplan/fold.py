"""Folding `.plan/` into a task's work commit, for `tp task done ID --fold-plan`.

The work commit is HEAD, and it is amended, so it must be the task's and must not be published.

Flow:

1. `check_foldable` runs before the verify command and refuses with `E_USAGE`, changing nothing,
   unless each check passes, in this order:
   `_require_top` (`git rev-parse --show-toplevel`): the store is in a git repository;
   `_check_tracked` (`git check-ignore -q -- .plan`): git does not ignore `.plan/`;
   `_check_trailer` (`git log -1 --format=%B HEAD`): HEAD's message has the task's trailer line;
   `_check_unpublished` (`git for-each-ref --contains HEAD refs/remotes/`, then
   `git merge-base --is-ancestor HEAD <main_ref>`): HEAD is on no remote-tracking ref and is not
   reachable from `main_ref`; a `main_ref` git cannot resolve refuses too, since the check must
   not pass on a question it could not answer;
   `_check_nothing_staged` (`git diff --cached --name-only -z`): the index matches HEAD.
   It returns the repository's top level.
2. Once the task is closed, `fold_plan` stages `.plan/` (`git add -A -- .plan`) and amends HEAD
   with its message unchanged (`git commit --amend --no-edit -- .plan`), so only `.plan/` joins
   the commit. The repository's hooks run as usual. It returns the amended commit, or, when git
   refused, why: the store change stands either way.
"""

import dataclasses
import subprocess
from pathlib import Path

from .changes import plan_prefix, repository
from .commits import trailer_ids, trailer_line
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git

# `git merge-base --is-ancestor` exits 1 when the commit is not an ancestor; other codes are errors.
NOT_ANCESTOR = 1
COMMIT_PLAN_HINT = "close with `--commit-plan` instead, which commits .plan/ on its own"


@dataclasses.dataclass(frozen=True)
class FoldTarget:
    """What `--fold-plan` folds for: the task, the trailer naming it, and the main line."""

    task_id: str
    trailer: str
    main_ref: str


@dataclasses.dataclass(frozen=True)
class Folded:
    """The amended HEAD, or why git could not amend it."""

    sha: str | None
    failure: str | None = None


def _last_line(result: subprocess.CompletedProcess[str] | None) -> str:
    """Return the last line git wrote, or why there is none."""
    if result is None:
        return "git is not installed"
    lines = (result.stdout + result.stderr).strip().splitlines()
    return lines[-1] if lines else "no output"


def _refusal(reason: str, hint: str) -> TpError:
    """Return the `E_USAGE` refusal of `--fold-plan`, saying why and what to do instead."""
    return TpError(ErrorCode.E_USAGE, f"--fold-plan refused: {reason}", hint=hint)


def _require_top(root: Path, run: Runner) -> Path:
    """Return the repository holding `root`, or refuse outside one.

    Raises:
        TpError: `E_USAGE` when `root` is not in a git repository.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _refusal(...)` as a class; it raises TpError
    top = repository(root, run)
    if top is None:
        reason = f"{root} is not in a git repository, so there is no commit to amend"
        raise _refusal(reason, "close with plain `tp task done`")
    return top


def _check_tracked(top: Path, prefix: str, run: Runner) -> None:
    """Refuse when git ignores `.plan/`, which then has nothing to fold.

    Raises:
        TpError: `E_USAGE` when git ignores the store's directory.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _refusal(...)` as a class; it raises TpError
    ignored = run_git(top, ["check-ignore", "-q", "--", prefix], run)
    if ignored is not None and ignored.returncode == 0:
        reason = f"git ignores {prefix}, so it cannot be committed"
        raise _refusal(reason, "close with plain `tp task done`")


def _check_trailer(top: Path, target: FoldTarget, run: Runner) -> None:
    """Refuse unless HEAD's message carries the task's trailer line.

    Raises:
        TpError: `E_USAGE` when there is no HEAD, or its message does not name the task.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _refusal(...)` as a class; it raises TpError
    line = trailer_line(target.trailer, target.task_id)
    hint = f"commit the work with `{line}` ending its message (`tp task trailer ID`), or {COMMIT_PLAN_HINT}"
    message = run_git(top, ["log", "-1", "--format=%B", "HEAD"], run)
    if message is None or message.returncode != 0:
        reason = "HEAD has no commit to amend"
        raise _refusal(reason, hint)
    if target.task_id not in trailer_ids(message.stdout, target.trailer):
        reason = f"HEAD's message has no `{line}` line, so it is not {target.task_id}'s work commit"
        raise _refusal(reason, hint)


def _check_unpublished(top: Path, main_ref: str, run: Runner) -> None:
    """Refuse when HEAD is on a remote-tracking ref or reachable from `main_ref`.

    Raises:
        TpError: `E_USAGE` when HEAD is published, or git cannot tell whether it is.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _refusal(...)` as a class; it raises TpError
    args = ["for-each-ref", "--contains", "HEAD", "--format=%(refname:short)", "refs/remotes/"]
    remote = run_git(top, args, run)
    if remote is None or remote.returncode != 0:
        reason = f"git cannot tell whether HEAD was pushed: {_last_line(remote)}"
        raise _refusal(reason, COMMIT_PLAN_HINT)
    pushed = remote.stdout.split()
    if pushed:
        reason = f"HEAD is on {pushed[0]}, so amending it would rewrite a pushed commit"
        raise _refusal(reason, f"make a new commit with the trailer, or {COMMIT_PLAN_HINT}")
    merged = run_git(top, ["merge-base", "--is-ancestor", "HEAD", main_ref], run)
    if merged is not None and merged.returncode == 0:
        reason = f"HEAD is on {main_ref}, so amending it would rewrite the main line"
        raise _refusal(reason, f"do the work on a branch, or {COMMIT_PLAN_HINT}")
    if merged is None or merged.returncode != NOT_ANCESTOR:
        reason = f"git cannot tell whether HEAD is on {main_ref}: {_last_line(merged)}"
        raise _refusal(reason, "check `main_ref` in .plan/config.toml names a branch here")


def _check_nothing_staged(top: Path, run: Runner) -> None:
    """Refuse when the index holds changes, which an amend would sweep into the work commit.

    Raises:
        TpError: `E_USAGE` when something is staged, or git cannot read the index.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _refusal(...)` as a class; it raises TpError
    staged = run_git(top, ["diff", "--cached", "--name-only", "-z"], run)
    if staged is None or staged.returncode != 0:
        reason = f"git cannot read the index: {_last_line(staged)}"
        raise _refusal(reason, "check the repository")
    names = [name for name in staged.stdout.split("\0") if name]
    if names:
        reason = f"{len(names)} path(s) are staged, {names[0]} first"
        raise _refusal(reason, "commit them or unstage them (`git restore --staged PATH`)")


def check_foldable(root: Path, target: FoldTarget, run: Runner = subprocess.run) -> Path:
    """Return the repository whose HEAD `--fold-plan` may amend, or refuse with the reason.

    Args:
        root: The repo root holding `.plan/`.
        target: The task, its trailer token and `main_ref`.
        run: Runs git; replaced in tests.

    Returns:
        The repository's top-level directory.

    Raises:
        TpError: `E_USAGE` naming the first check that failed.
    """  # noqa: DOC502 - the checks it calls raise it
    top = _require_top(root, run)
    _check_tracked(top, plan_prefix(top, root).rstrip("/"), run)
    _check_trailer(top, target, run)
    _check_unpublished(top, target.main_ref, run)
    _check_nothing_staged(top, run)
    return top


def fold_plan(top: Path, root: Path, run: Runner = subprocess.run) -> Folded:
    """Stage `.plan/` and amend HEAD to hold it, its message unchanged.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The amended commit's SHA; or no SHA and git's reason when staging or the amend failed.
    """
    prefix = plan_prefix(top, root).rstrip("/")
    added = run_git(top, ["add", "-A", "--", prefix], run)
    if added is None or added.returncode != 0:
        return Folded(sha=None, failure=f"git could not stage .plan/: {_last_line(added)}")
    amended = run_git(top, ["commit", "--amend", "--no-edit", "--", prefix], run)
    if amended is None or amended.returncode != 0:
        return Folded(sha=None, failure=f"git could not amend HEAD: {_last_line(amended)}")
    head = run_git(top, ["rev-parse", "HEAD"], run)
    return Folded(sha=head.stdout.strip() if head is not None else None)
