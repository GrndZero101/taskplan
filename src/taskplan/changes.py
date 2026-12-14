"""The files a task changed, read from git through an injectable runner.

A task's changes are the files that differ between `git merge-base <main_ref> HEAD` and the
working tree, plus untracked files git does not ignore, minus the store's own `.plan/`.

Flow of `task_changes`:

1. `_toplevel` finds the repository; outside one there are no changes to read (`in_repo` false).
2. On `main_ref` itself the list is empty, and `note` says why: there is no branch to compare.
3. `_merge_base` finds where the branch left `main_ref`; a `main_ref` that does not resolve is
   `E_GIT`, since a guard that cannot read the diff must not pass.
4. `changed_since` lists the tracked files that differ from that commit (`git diff --name-only`)
   and the untracked ones (`git ls-files --others --exclude-standard`), drops `.plan/`, and sorts.

`changed_since` also serves sign-offs: a review is stale once any file outside `.plan/` differs
from the commit it saw.
"""

import dataclasses
import subprocess
from pathlib import Path

from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git

PLAN_DIR = ".plan"


@dataclasses.dataclass(frozen=True)
class ChangeSet:
    """A task's changed files, repo-relative with `/` separators, and why there may be none."""

    in_repo: bool
    files: list[str]
    base: str | None = None
    note: str | None = None


def _toplevel(root: Path, run: Runner) -> Path | None:
    """Return the repository's top-level directory, or None outside a repository."""
    result = run_git(root, ["rev-parse", "--show-toplevel"], run)
    if result is None or result.returncode != 0 or not result.stdout.strip():
        return None
    return Path(result.stdout.strip())


def _git_error(what: str, result: subprocess.CompletedProcess[str] | None) -> TpError:
    """Return `E_GIT` for a git call that failed, with the tail of its output."""
    detail = (result.stderr or result.stdout).strip() if result is not None else "git not found"
    return TpError(
        ErrorCode.E_GIT,
        f"git could not {what}: {detail[-500:] or 'no output'}",
        details={"git": detail[-2000:]},
        hint="check `main_ref` in .plan/config.toml names a branch that exists here",
    )


def _branch(top: Path, run: Runner) -> str | None:
    """Return the branch checked out, or None on a detached HEAD."""
    result = run_git(top, ["rev-parse", "--abbrev-ref", "HEAD"], run)
    if result is None or result.returncode != 0:
        return None
    name = result.stdout.strip()
    return None if name == "HEAD" else name


def _merge_base(top: Path, main_ref: str, run: Runner) -> str:
    """Return the commit where HEAD's history left `main_ref`.

    Args:
        top: The repository's top-level directory.
        main_ref: The branch to compare against.
        run: Runs git; replaced in tests.

    Returns:
        The merge-base commit's SHA.

    Raises:
        TpError: `E_GIT` when git cannot find a merge base.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _git_error(...)` as a class; it raises TpError
    result = run_git(top, ["merge-base", main_ref, "HEAD"], run)
    if result is None or result.returncode != 0 or not result.stdout.strip():
        what = f"find where HEAD left {main_ref}"
        raise _git_error(what, result)
    return result.stdout.strip()


def _names(text: str) -> list[str]:
    """Return the NUL-separated paths in git's `-z` output."""
    return [name for name in text.split("\0") if name]


def plan_prefix(top: Path, store_root: Path) -> str:
    """Return the store's `.plan/` directory relative to the repository, ending in `/`.

    Args:
        top: The repository's top-level directory.
        store_root: The repo root holding `.plan/`.

    Returns:
        The `/`-separated prefix, or `.plan/` when the store lies outside the repository.
    """
    plan_dir = (store_root / PLAN_DIR).resolve()
    try:
        return plan_dir.relative_to(top.resolve()).as_posix() + "/"
    except ValueError:
        return PLAN_DIR + "/"


def changed_since(top: Path, commit: str, store_root: Path, run: Runner) -> list[str]:
    """Return the files outside `.plan/` that differ between `commit` and the working tree.

    Args:
        top: The repository's top-level directory.
        commit: The commit to compare the working tree against.
        store_root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The sorted repo-relative paths, tracked and untracked, with `/` separators.

    Raises:
        TpError: `E_GIT` when git cannot diff against `commit` or list untracked files.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _git_error(...)` as a class; it raises TpError
    tracked = run_git(top, ["diff", "--name-only", "--no-renames", "-z", commit, "--"], run)
    if tracked is None or tracked.returncode != 0:
        what = f"diff against {commit}"
        raise _git_error(what, tracked)
    untracked = run_git(
        top, ["ls-files", "--others", "--exclude-standard", "--full-name", "-z"], run
    )
    if untracked is None or untracked.returncode != 0:
        what = "list untracked files"
        raise _git_error(what, untracked)
    prefix = plan_prefix(top, store_root)
    names = set(_names(tracked.stdout)) | set(_names(untracked.stdout))
    return sorted(name for name in names if not name.startswith(prefix))


def repository(root: Path, run: Runner = subprocess.run) -> Path | None:
    """Return the top level of the repository holding `root`, or None outside one.

    Args:
        root: A directory inside the repository.
        run: Runs git; replaced in tests.

    Returns:
        The repository's top-level directory, or None.
    """
    return _toplevel(root, run)


def task_changes(root: Path, main_ref: str, run: Runner = subprocess.run) -> ChangeSet:
    """Return the files the branch checked out in `root` changed since it left `main_ref`.

    Args:
        root: The repo root holding `.plan/`.
        main_ref: The branch to compare against.
        run: Runs git; replaced in tests.

    Returns:
        The change set; `in_repo` is false outside a repository and `files` is empty on `main_ref`.

    Raises:
        TpError: `E_GIT` when `main_ref` does not resolve or git cannot read the diff.
    """  # noqa: DOC502 - ruff reads `raise _git_error(...)` as a class; it raises TpError
    top = _toplevel(root, run)
    if top is None:
        return ChangeSet(in_repo=False, files=[], note="not a git repository")
    if _branch(top, run) == main_ref:
        return ChangeSet(in_repo=True, files=[], note=f"on {main_ref}: no branch to compare")
    base = _merge_base(top, main_ref, run)
    return ChangeSet(in_repo=True, files=changed_since(top, base, root, run), base=base)
