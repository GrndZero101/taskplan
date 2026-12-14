"""The git facts `tp` reads: the SHA of HEAD, and the configured user name; and `run_git`.

`head_sha` serves `tp task done --commit-head`; `current_branch` is recorded by every `tp task done` in a
repository; `git_user_name` records who ran `tp task approve`. Every call takes the subprocess runner as
a parameter, so a test can pin it.
"""

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from .errors import ErrorCode, TpError

Runner = Callable[..., subprocess.CompletedProcess[str]]


def run_git(
    root: Path, args: list[str], run: Runner = subprocess.run
) -> subprocess.CompletedProcess[str] | None:
    """Run git with `args` in `root` and capture its output; None when git is not installed.

    Args:
        root: The directory to run git in.
        args: The git arguments, without `git` itself.
        run: Runs the command; replaced in tests.

    Returns:
        The finished process, or `None` when git is not on `PATH`.
    """
    git = shutil.which("git")
    if git is None:
        return None
    return run(
        [git, *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def head_sha(root: Path, run: Runner = subprocess.run) -> str:
    """Return the full SHA of HEAD in the repo at `root`, or raise naming what went wrong.

    Args:
        root: The repo to read.
        run: Runs the command; replaced in tests.

    Returns:
        The 40-character commit SHA.

    Raises:
        TpError: `E_VALIDATION` when git is not on `PATH` or HEAD cannot be read.
    """
    git = shutil.which("git")
    if git is None:
        raise TpError(
            ErrorCode.E_VALIDATION, "git is not on PATH", hint="install git, or pass --commit SHA"
        )
    result = run(
        [git, "rev-parse", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    sha = result.stdout.strip()
    if result.returncode != 0 or not sha:
        raise TpError(
            ErrorCode.E_VALIDATION,
            f"cannot read HEAD in {root}: {result.stderr.strip() or 'no output'}",
            hint="commit first, or pass --commit SHA",
        )
    return sha


def head_or_none(root: Path, run: Runner = subprocess.run) -> str | None:
    """Return the full SHA of HEAD in `root`, or None outside git or before the first commit.

    Args:
        root: The directory to read.
        run: Runs the command; replaced in tests.

    Returns:
        The commit SHA, or `None` when there is none.
    """
    result = run_git(root, ["rev-parse", "--verify", "-q", "HEAD"], run)
    if result is None or result.returncode != 0:
        return None
    return result.stdout.strip() or None


def current_branch(root: Path, run: Runner = subprocess.run) -> str | None:
    """Return the branch checked out in `root`, or None outside git or on a detached HEAD.

    Args:
        root: The directory to read.
        run: Runs the command; replaced in tests.

    Returns:
        The branch name, or `None` when there is none.
    """
    git = shutil.which("git")
    if git is None:
        return None
    result = run(
        [git, "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    name = result.stdout.strip()
    if result.returncode != 0 or not name or name == "HEAD":
        return None
    return name


def git_user_name(root: Path, run: Runner = subprocess.run) -> str | None:
    """Return `git config user.name` in the repo at `root`, or None when git or it is missing.

    Args:
        root: The directory to read the config from.
        run: Runs the command; replaced in tests.

    Returns:
        The configured name, or `None` when git or the name is missing.
    """
    git = shutil.which("git")
    if git is None:
        return None
    result = run(
        [git, "config", "user.name"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    name = result.stdout.strip()
    return name if result.returncode == 0 and name else None
