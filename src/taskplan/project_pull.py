"""Fast-forward a fetched project that is only behind its upstream: `tp projects sync --pull`.

`tp projects sync --pull` calls `pull_rows` with the rows `project_sync.sync_projects` returned.
For each one, `pull_row` decides, in order:

1. Skipped: the row is not `ok` (skipped, failed or no upstream: its own reason is kept), its tree
   is dirty, or its branch has diverged from the upstream. Nothing is merged or rebased.
2. Current: it is not behind, so there is nothing to pull.
3. Otherwise `git merge --ff-only @{u}` runs. Pulled when it succeeds, and the row's behind count
   becomes 0; failed, with git's message, when it does not.
"""

import dataclasses
import subprocess
from pathlib import Path

from .gitinfo import Runner, run_git
from .project_sync import ProjectSync, PullOutcome


@dataclasses.dataclass(frozen=True)
class _Decision:
    """Whether a row should be fast-forwarded, and if not, what to report instead."""

    outcome: PullOutcome | None
    reason: str | None = None


def _decide(row: ProjectSync) -> _Decision:
    """Return what to report for `row` without pulling, or an empty decision to fast-forward it."""
    if row.outcome != "ok":
        return _Decision("skipped", row.reason or row.outcome)
    if row.dirty:
        return _Decision("skipped", "dirty tree")
    if row.ahead and row.behind:
        return _Decision("skipped", f"diverged: {row.ahead} ahead, {row.behind} behind")
    if not row.behind:
        return _Decision("current")
    return _Decision(None)


def _fast_forward(root: Path, run: Runner) -> str | None:
    """Return why `git merge --ff-only @{u}` in `root` failed, or None when it succeeded."""
    result = run_git(root, ["merge", "--ff-only", "--quiet", "@{u}"], run)
    if result is None:
        return "git is not on PATH"
    if result.returncode != 0:
        return f"git merge --ff-only failed: {result.stderr.strip() or result.returncode}"
    return None


def pull_row(row: ProjectSync, run: Runner = subprocess.run) -> ProjectSync:
    """Fast-forward the project in `row` when it is clean and only behind; return the new row.

    Args:
        row: The project as `sync_project` reported it.
        run: Runs each git command; replaced in tests.

    Returns:
        The row with `pull` and `pull_reason` set, and `behind` at 0 when it was pulled.
    """
    decision = _decide(row)
    if decision.outcome is not None or row.root is None:
        return dataclasses.replace(row, pull=decision.outcome, pull_reason=decision.reason)
    failure = _fast_forward(Path(row.root), run)
    if failure is not None:
        return dataclasses.replace(row, pull="failed", pull_reason=failure)
    return dataclasses.replace(row, pull="pulled", behind=0)


def pull_rows(rows: list[ProjectSync], run: Runner = subprocess.run) -> list[ProjectSync]:
    """Return each row after fast-forwarding those that can be, in order, past any failure.

    Args:
        rows: The projects as `sync_projects` reported them.
        run: Runs each git command; replaced in tests.

    Returns:
        One row per project, each with its pull outcome.
    """
    return [pull_row(row, run) for row in rows]
