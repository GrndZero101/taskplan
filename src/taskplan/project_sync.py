"""Fetch every registered project from its remote and report where each stands against it.

`tp projects sync` calls `sync_projects` with the registry's entry states. For each one,
`sync_project` decides, in order:

1. Skipped: the entry's root cannot be resolved on this host, or does not exist there.
2. Failed: `git fetch` (`_fetch`) exits non-zero, times out, or git is not installed. The fetch
   runs with `GIT_TERMINAL_PROMPT=0`, and ssh in batch mode unless `GIT_SSH_COMMAND` is set, so
   a credential prompt fails at once instead of waiting; the timeout covers a dead remote.
3. Otherwise `_position` reads the branch, its upstream, the ahead and behind counts and whether
   the tree is dirty. With no upstream the outcome is `no-upstream`, else `ok`.

Nothing is merged or pulled here: the report says what a pull would bring. `project_pull` fills
`pull` and `pull_reason` when the owner asks for `--pull`, and `project_push` fills `push` and
`push_reason` for `--push`.
Every git call goes through the injected runner, so a test can use real repositories.
"""

import dataclasses
import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from .gitinfo import Runner, current_branch, run_git
from .registry_check import EntryState

type SyncOutcome = Literal["ok", "no-upstream", "skipped", "failed"]
type PullOutcome = Literal["pulled", "current", "skipped", "failed"]
type PushOutcome = Literal["pushed", "current", "skipped", "failed"]

DEFAULT_TIMEOUT = 60.0
_BATCH_SSH = "ssh -o BatchMode=yes"


@dataclasses.dataclass(frozen=True)
class ProjectSync:
    """Where one registered project stands after fetching it."""

    name: str
    root: str | None
    outcome: SyncOutcome
    branch: str | None = None
    upstream: str | None = None
    ahead: int | None = None
    behind: int | None = None
    dirty: bool | None = None
    reason: str | None = None
    pull: PullOutcome | None = None
    pull_reason: str | None = None
    push: PushOutcome | None = None
    push_reason: str | None = None


@dataclasses.dataclass(frozen=True)
class _Position:
    """A repository's branch, upstream and counts against it, read after the fetch."""

    branch: str | None
    upstream: str | None
    ahead: int | None
    behind: int | None
    dirty: bool | None


def fetch_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return `environ` with git's prompts turned off, so a fetch never waits for a person.

    Args:
        environ: The environment to start from.

    Returns:
        A copy with `GIT_TERMINAL_PROMPT=0`, and ssh in batch mode unless `GIT_SSH_COMMAND` is set.
    """
    env = dict(environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_SSH_COMMAND", _BATCH_SSH)
    return env


def _fetch(root: Path, env: dict[str, str], timeout: float, run: Runner) -> str | None:
    """Return why `git fetch` in `root` failed, or None when it succeeded."""
    git = shutil.which("git")
    if git is None:
        return "git is not on PATH"
    try:
        result = run(
            [git, "fetch", "--quiet"],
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
        return f"git fetch timed out after {exc.timeout:g}s"
    if result.returncode != 0:
        message = result.stderr.strip() or f"exit {result.returncode}"
        return f"git fetch failed: {message}"
    return None


def _upstream(root: Path, run: Runner) -> str | None:
    """Return the upstream of the checked-out branch, e.g. origin/main, or None when it has none."""
    result = run_git(root, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], run)
    if result is None or result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _counts(root: Path, run: Runner) -> tuple[int, int] | None:
    """Return (ahead, behind) of HEAD against its upstream, or None when they cannot be read."""
    result = run_git(root, ["rev-list", "--left-right", "--count", "HEAD...@{u}"], run)
    if result is None or result.returncode != 0:
        return None
    parts = result.stdout.split()
    if len(parts) != 2:  # noqa: PLR2004 - rev-list --left-right --count prints two numbers
        return None
    return int(parts[0]), int(parts[1])


def _dirty(root: Path, run: Runner) -> bool | None:
    """Return whether the working tree has changes, or None when git cannot say."""
    result = run_git(root, ["status", "--porcelain"], run)
    if result is None or result.returncode != 0:
        return None
    return bool(result.stdout.strip())


def _position(root: Path, run: Runner) -> _Position:
    """Return where the repository at `root` stands against its upstream."""
    branch = current_branch(root, run)
    upstream = _upstream(root, run)
    counts = None if upstream is None else _counts(root, run)
    ahead, behind = (None, None) if counts is None else counts
    return _Position(branch, upstream, ahead, behind, _dirty(root, run))


def _skip_reason(state: EntryState) -> str | None:
    """Return why the entry cannot be fetched on this host, or None when its root exists."""
    if state.root is None:
        return state.error or "its path does not resolve on this host"
    if not state.exists:
        return f"{state.root} does not exist on this host"
    return None


def sync_project(
    state: EntryState,
    environ: Mapping[str, str] = os.environ,
    timeout: float = DEFAULT_TIMEOUT,
    run: Runner = subprocess.run,
) -> ProjectSync:
    """Fetch one registered project and return where it stands; never raises for its fault.

    Args:
        state: The registry entry, as this host resolves it.
        environ: The environment the fetch starts from.
        timeout: Seconds the fetch may take before it counts as failed.
        run: Runs each git command; replaced in tests.

    Returns:
        The project's outcome, with its branch, upstream, counts and dirtiness when read.
    """
    root = None if state.root is None else str(state.root)
    reason = _skip_reason(state)
    if reason is not None or state.root is None:
        return ProjectSync(state.name, root, "skipped", reason=reason)
    failure = _fetch(state.root, fetch_env(environ), timeout, run)
    if failure is not None:
        return ProjectSync(state.name, root, "failed", reason=failure)
    where = _position(state.root, run)
    outcome: SyncOutcome = "ok" if where.upstream is not None else "no-upstream"
    reason = None if where.upstream is not None else "the branch has no upstream"
    if where.branch is None:
        reason = "HEAD is detached or the branch has no commits"
    return ProjectSync(
        state.name,
        root,
        outcome,
        branch=where.branch,
        upstream=where.upstream,
        ahead=where.ahead,
        behind=where.behind,
        dirty=where.dirty,
        reason=reason,
    )


def sync_projects(
    states: list[EntryState],
    environ: Mapping[str, str] = os.environ,
    timeout: float = DEFAULT_TIMEOUT,
    run: Runner = subprocess.run,
) -> list[ProjectSync]:
    """Return each entry's outcome after fetching it, in order, past any failure.

    Args:
        states: The registry entries to fetch.
        environ: The environment each fetch starts from.
        timeout: Seconds each fetch may take.
        run: Runs each git command; replaced in tests.

    Returns:
        One outcome per entry.
    """
    return [sync_project(state, environ, timeout, run) for state in states]
