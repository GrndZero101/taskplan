"""`tp store preflight`: the preconditions a step checks before it starts, each reported pass or fail.

Built-in checks, inside a git repository (`_git_checks`):

- `git-repo`: the store is in a git repository; outside one, the next two are not run;
- `clean-tree`: nothing changed or untracked outside `.plan/` (`gitops.dirty_files`);
- `not-main`: HEAD is not on `main_ref`, unless `preflight_allow_main = true`.

Then each of the project's own commands (`preflight = ["docker info"]`), run like a verify command
through the verify shell with the verify timeout (`_command_check`). Its output is kept as
`verify_output` says: in the check's `output` (`store`), in `.plan/.verify/preflight-N.txt`
(`local`), or nowhere (`none`).

`tp task start` with `preflight_on_start = true` runs them first; with `--branch` it runs `clean-tree`
alone, cuts the branch, then runs the rest (`include_clean=False`), so `not-main` sees the new
branch.
"""

import dataclasses
import os
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

from .changes import repository
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git
from .gitops import dirty_files
from .models import VerifyResult
from .store import StorePaths
from .verify import run_verify
from .verify_output import OutputMode, write_local

LISTED_FILES = 10


@dataclasses.dataclass(frozen=True)
class Check:
    """One precondition and whether it holds; `output` or `output_file` for a command's output."""

    name: str
    ok: bool
    detail: str
    output: str | None = None
    output_file: str | None = None


@dataclasses.dataclass(frozen=True)
class PreflightPolicy:
    """The project's preflight settings."""

    main_ref: str = "main"
    allow_main: bool = False
    commands: tuple[str, ...] = ()
    shell: str = "bash"
    timeout: float = 600.0
    output: OutputMode = OutputMode.store


@dataclasses.dataclass(frozen=True)
class PreflightTools:
    """The side effects, injectable: git, the command runner, and the environment."""

    git: Runner = subprocess.run
    run: Callable[..., VerifyResult] = run_verify
    environ: Mapping[str, str] = dataclasses.field(default_factory=os.environ.copy)


def clean_tree_check(top: Path, root: Path, git: Runner) -> Check:
    """Return whether the working tree is clean outside `.plan/`.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.
        git: Runs git; replaced in tests.

    Returns:
        The `clean-tree` check, listing the first changed files when it fails.
    """
    dirty = dirty_files(top, root, git)
    if not dirty:
        return Check("clean-tree", ok=True, detail="clean outside .plan/")
    shown = ", ".join(dirty[:LISTED_FILES]) + (" ..." if len(dirty) > LISTED_FILES else "")
    return Check("clean-tree", ok=False, detail=f"{len(dirty)} changed or untracked: {shown}")


def _not_main_check(top: Path, policy: PreflightPolicy, git: Runner) -> Check:
    """Return whether HEAD is off `main_ref`, or allowed on it."""
    result = run_git(top, ["rev-parse", "--abbrev-ref", "HEAD"], git)
    branch = result.stdout.strip() if result is not None and result.returncode == 0 else ""
    on_main = branch == policy.main_ref
    if on_main and not policy.allow_main:
        return Check("not-main", ok=False, detail=f"on {policy.main_ref}; start a branch first")
    detail = f"on {branch or 'a detached HEAD'}" + (" (allowed)" if on_main else "")
    return Check("not-main", ok=True, detail=detail)


def _git_checks(
    root: Path, policy: PreflightPolicy, git: Runner, *, include_clean: bool
) -> list[Check]:
    """Return the built-in checks: in a repository, a clean tree, and not on `main_ref`."""
    top = repository(root, git)
    if top is None:
        return [Check("git-repo", ok=False, detail=f"{root} is not in a git repository")]
    checks = [Check("git-repo", ok=True, detail=str(top))]
    if include_clean:
        checks.append(clean_tree_check(top, root, git))
    checks.append(_not_main_check(top, policy, git))
    return checks


def _command_check(
    number: int, command: str, paths: StorePaths, policy: PreflightPolicy, tools: PreflightTools
) -> Check:
    """Return the report of running one project command, keeping its output as `verify_output` says."""
    result = tools.run(
        command,
        cwd=paths.root,
        timeout=policy.timeout,
        env=dict(tools.environ),
        shell=policy.shell,
    )
    verdict = "timed out" if result.timed_out else f"exit {result.exit_code}"
    detail = f"{verdict} in {result.duration_s:g}s"
    if policy.output is OutputMode.store:
        return Check(command, ok=result.passed, detail=detail, output=result.output_tail)
    if policy.output is OutputMode.local:
        where = write_local(paths, f"preflight-{number}", result.output_tail)
        return Check(command, ok=result.passed, detail=detail, output_file=where)
    return Check(command, ok=result.passed, detail=detail)


def run_preflight(
    paths: StorePaths,
    policy: PreflightPolicy,
    tools: PreflightTools | None = None,
    *,
    include_clean: bool = True,
) -> list[Check]:
    """Run the built-in checks, then the project's commands; return every result.

    Args:
        paths: The store's paths, whose root the commands run in.
        policy: What to check and how.
        tools: The git runner, command runner and environment; real ones when `None`.
        include_clean: Whether to include the clean-tree check.

    Returns:
        One check per built-in check, then one per command.
    """
    chosen = tools or PreflightTools()
    checks = _git_checks(paths.root, policy, chosen.git, include_clean=include_clean)
    for number, command in enumerate(policy.commands, start=1):
        checks.append(_command_check(number, command, paths, policy, chosen))
    return checks


def preflight_failure(checks: list[Check]) -> TpError | None:
    """Return `E_PREFLIGHT` listing every check when any failed, else None.

    Args:
        checks: The results of `run_preflight`.

    Returns:
        The error to raise, or `None` when every check passed.
    """
    failed = [check.name for check in checks if not check.ok]
    if not failed:
        return None
    return TpError(
        ErrorCode.E_PREFLIGHT,
        f"preflight failed: {', '.join(failed)}",
        details={"checks": [dataclasses.asdict(check) for check in checks]},
        hint="fix each failed check; `tp store preflight` runs them again",
    )
