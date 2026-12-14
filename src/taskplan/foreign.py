"""Commands aimed at another project's store: telling one apart, and what changes for it.

A command is *foreign* when the store it acts on (named by `--root`, `--project`, a qualified id,
or `TP_ROOT` / `TP_PROJECT`) is not the store found from the current directory. `aimed_elsewhere`
decides; `options.runtime` asks it once per command. Three things follow for a foreign command:

1. Its settings come from `config.load_settings(..., foreign=True)`, which reads only
   `RUN_VARIABLES` from the environment, so the caller's shell cannot loosen the target's rules.
   `ignored_variables` names what was dropped, for a debug line each.
2. Its store runs `git_write_guard` before every write: refused while the target repository is
   mid-merge, rebase, cherry-pick or revert (`operation_in_progress`); a warning when it is on
   `main_ref` or has changes outside `.plan/`; and a warning that the change is left uncommitted.
3. Every event it writes carries `origin`, from `origin_name`: the registered name of the store
   the command came from, or "unregistered"; "external" from a private store into a public one
   (`visibility.visible_origin`).
"""

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

from loguru import logger

from .errors import ErrorCode, TpError
from .gitinfo import Runner, current_branch, run_git
from .gitops import dirty_files, repository
from .projects import project_name_for, settings_root
from .registry import load_registry, registry_path
from .store import find_root
from .visibility import PUBLIC, Visibility, home_visibility, visible_origin

ENV_PREFIX = "TP_"
ROOT_VARIABLE = "TP_ROOT"
PROJECT_VARIABLE = "TP_PROJECT"
# The variables a foreign command still reads: how to print, who is acting, and where to act.
RUN_VARIABLES = frozenset({
    "TP_JSON",
    "TP_QUIET",
    "TP_VERBOSE",
    "TP_ACTOR",
    ROOT_VARIABLE,
    PROJECT_VARIABLE,
})
# Variables that are not settings at all, so filtering them out would mean nothing.
NOT_SETTINGS = frozenset({"TP_REGISTRY"})
UNREGISTERED = "unregistered"
# Files git keeps in its directory while an operation waits to be finished.
IN_PROGRESS_MARKERS: tuple[tuple[str, str], ...] = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
)


def aimed_root(
    root: Path | None, project: str | None, environ: Mapping[str, str] = os.environ
) -> Path | None:
    """Return the root the flags, else `TP_ROOT` / `TP_PROJECT`, aim at; None for neither.

    Args:
        root: The `--root` flag.
        project: The `--project` flag.
        environ: The environment holding `TP_ROOT` and `TP_PROJECT`.

    Returns:
        The root aimed at, or None when nothing aims anywhere.
    """
    given_root = root
    if given_root is None and environ.get(ROOT_VARIABLE):
        given_root = Path(environ[ROOT_VARIABLE])
    given_project = project or environ.get(PROJECT_VARIABLE) or None
    return settings_root(given_root, given_project, require_store=False)


def aimed_elsewhere(target: Path | None, cwd: Path) -> bool:
    """Return True when `target` is not the store found from `cwd`.

    Args:
        target: The root the command aims at, or None when it aims nowhere.
        cwd: The directory the command runs in.

    Returns:
        True when `target` names a different store than the one at `cwd`.
    """
    if target is None:
        return False
    home = find_root(cwd)
    return home is None or home.resolve() != target.resolve()


def ignored_variables(environ: Mapping[str, str] = os.environ) -> list[str]:
    """Return the `TP_*` variables a foreign command does not read, sorted.

    Args:
        environ: The environment to scan.

    Returns:
        The upper-cased names of the ignored variables.
    """
    ignored: list[str] = []
    for name in environ:
        upper = name.upper()
        if upper.startswith(ENV_PREFIX) and upper not in RUN_VARIABLES | NOT_SETTINGS:
            ignored.append(upper)
    return sorted(ignored)


def origin_name(
    cwd: Path, target: Visibility = PUBLIC, environ: Mapping[str, str] = os.environ
) -> str:
    """Return what a foreign write into a store of visibility `target` records as its origin.

    The registered name of the store found from `cwd`, or "unregistered"; "external" when that
    store is private and the target public.

    Args:
        cwd: The directory the command runs in.
        target: The visibility of the store being written to.
        environ: The environment the registry is located from.

    Returns:
        The origin name to record.
    """
    home = find_root(cwd)
    if home is None:
        return UNREGISTERED
    registry = load_registry(registry_path(environ))
    name = project_name_for(home, registry, environ) or UNREGISTERED
    return visible_origin(name, home_visibility(home), target)


def operation_in_progress(top: Path, git: Runner = subprocess.run) -> str | None:
    """Return the git operation waiting to be finished in `top` (merge, rebase, ...), or None.

    Args:
        top: The repository's top-level directory.
        git: Runs git; replaced in tests.

    Returns:
        The operation's name, or None when none is in progress or git cannot say.
    """
    result = run_git(top, ["rev-parse", "--absolute-git-dir"], git)
    if result is None or result.returncode != 0:
        return None
    git_dir = Path(result.stdout.strip())
    for marker, operation in IN_PROGRESS_MARKERS:
        if (git_dir / marker).exists():
            return operation
    return None


def git_write_guard(root: Path, main_ref: str, git: Runner = subprocess.run) -> None:
    """Check the target repository before a foreign write: refuse mid-operation, else warn.

    Args:
        root: The repo root being written to.
        main_ref: The branch name that counts as main.
        git: Runs git; replaced in tests.

    Raises:
        TpError: `E_GIT` when the repository is in the middle of a merge, rebase or similar.
    """
    top = repository(root, git)
    if top is None:
        logger.warning("writing to {}, which is not in a git repository", root)
        return
    operation = operation_in_progress(top, git)
    if operation is not None:
        raise TpError(
            ErrorCode.E_GIT,
            f"{top} is in the middle of a {operation}; tp will not write to it now",
            details={"root": str(root), "operation": operation},
            hint=f"finish or abort the {operation} in {top} first",
        )
    if current_branch(top, git) == main_ref:
        logger.warning("{} is on {}; this change lands there", top, main_ref)
    dirty = dirty_files(top, root, git)
    if dirty:
        logger.warning("{} has {} changed file(s) outside .plan/", top, len(dirty))
    logger.warning("writing to {}; the change is left uncommitted there", root)
