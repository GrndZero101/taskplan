"""Push a fetched project that is only ahead of its upstream: `tp projects sync --push`.

`tp projects sync --push` calls `push_rows` with the rows `project_sync.sync_projects` returned,
after any `--pull`. For each one, `push_row` decides, in order:

1. Skipped: the row is not `ok` (skipped, failed or no upstream: its own reason is kept), or its
   branch is behind its upstream, diverged or not. Nothing is forced.
2. Current: it is not ahead, so there is nothing to push.
3. Otherwise `_target` reads the branch's remote and merge ref from git config, and `_push` runs
   `git push <remote> HEAD:<merge ref>`, with the same prompt-free environment and timeout as the
   fetch. Pushed when it succeeds, and the row's ahead count becomes 0; failed, with git's message,
   when it does not. The push never carries `--force` or `--force-with-lease`.

A dirty tree does not stop a push: only commits are pushed, and the files are left as they are.
"""

import dataclasses
import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

from .gitinfo import Runner, run_git
from .project_sync import DEFAULT_TIMEOUT, ProjectSync, PushOutcome, fetch_env


@dataclasses.dataclass(frozen=True)
class _Decision:
    """Whether a row should be pushed, and if not, what to report instead."""

    outcome: PushOutcome | None
    reason: str | None = None


@dataclasses.dataclass(frozen=True)
class _Target:
    """Where the checked-out branch pushes: its remote and the ref it merges from there."""

    remote: str
    ref: str


def _decide(row: ProjectSync) -> _Decision:
    """Return what to report for `row` without pushing, or an empty decision to push it."""
    if row.outcome != "ok":
        return _Decision("skipped", row.reason or row.outcome)
    if row.ahead and row.behind:
        return _Decision("skipped", f"diverged: {row.ahead} ahead, {row.behind} behind")
    if row.behind:
        return _Decision("skipped", f"behind: {row.behind} to pull first")
    if not row.ahead:
        return _Decision("current")
    return _Decision(None)


def _config(root: Path, key: str, run: Runner) -> str | None:
    """Return the git config value of `key` in `root`, or None when it is unset."""
    result = run_git(root, ["config", "--get", key], run)
    if result is None or result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _target(root: Path, branch: str, run: Runner) -> _Target | None:
    """Return the remote and merge ref `branch` tracks, or None when git config lacks either."""
    remote = _config(root, f"branch.{branch}.remote", run)
    ref = _config(root, f"branch.{branch}.merge", run)
    if remote is None or ref is None:
        return None
    return _Target(remote, ref)


def _push(
    root: Path, target: _Target, env: dict[str, str], timeout: float, run: Runner
) -> str | None:
    """Return why `git push` of HEAD to `target` failed, or None when it succeeded."""
    git = shutil.which("git")
    if git is None:
        return "git is not on PATH"
    try:
        result = run(
            [git, "push", "--quiet", target.remote, f"HEAD:{target.ref}"],
            cwd=root,
            env=env,
            timeout=timeout,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return f"git push timed out after {exc.timeout:g}s"
    if result.returncode != 0:
        return f"git push failed: {result.stderr.strip() or result.returncode}"
    return None


def push_row(
    row: ProjectSync,
    environ: Mapping[str, str] = os.environ,
    timeout: float = DEFAULT_TIMEOUT,
    run: Runner = subprocess.run,
) -> ProjectSync:
    """Push the project in `row` when its branch is only ahead of its upstream; return the new row.

    Args:
        row: The project as `sync_project` (and perhaps `pull_row`) reported it.
        environ: The environment the push starts from.
        timeout: Seconds the push may take before it counts as failed.
        run: Runs each git command; replaced in tests.

    Returns:
        The row with `push` and `push_reason` set, and `ahead` at 0 when it was pushed.
    """
    decision = _decide(row)
    if decision.outcome is not None or row.root is None or row.branch is None:
        return dataclasses.replace(row, push=decision.outcome, push_reason=decision.reason)
    root = Path(row.root)
    target = _target(root, row.branch, run)
    if target is None:
        reason = f"branch.{row.branch}.remote or .merge is not set"
        return dataclasses.replace(row, push="skipped", push_reason=reason)
    failure = _push(root, target, fetch_env(environ), timeout, run)
    if failure is not None:
        return dataclasses.replace(row, push="failed", push_reason=failure)
    return dataclasses.replace(row, push="pushed", ahead=0)


def push_rows(
    rows: list[ProjectSync],
    environ: Mapping[str, str] = os.environ,
    timeout: float = DEFAULT_TIMEOUT,
    run: Runner = subprocess.run,
) -> list[ProjectSync]:
    """Return each row after pushing those that are only ahead, in order, past any failure.

    Args:
        rows: The projects as `sync_projects` reported them.
        environ: The environment each push starts from.
        timeout: Seconds each push may take.
        run: Runs each git command; replaced in tests.

    Returns:
        One row per project, each with its push outcome.
    """
    return [push_row(row, environ, timeout, run) for row in rows]
