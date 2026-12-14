"""The git steps `tp` takes for a task: a clean-tree check, a branch, and a commit of `.plan/`.

Every call goes through the injectable runner (`gitinfo.run_git`), so a test can pin it or build a
real repository on `tmp_path`.

- `dirty_files` lists what `git status` reports outside `.plan/`: what must be clean before
  `tp task start --branch` cuts a branch, and what `tp store preflight` checks.
- `branch_name` fills `branch_template` (`{id}`; `{slug}`: the title in lower case, words joined
  by `-`, at most 40 characters, cut at a word boundary; `{type}`: `commit_type`, the task's
  `meta.type` or else `feat`, `fix` or `chore` from its kind); `create_branch` refuses one that
  exists, then switches to it.
- `commit_plan` stages `.plan/` only and commits it with the message from `plan_commit_template`
  and the task's trailer. The repository's hooks run as usual; a failure is `E_GIT` with the tail
  of git's output, and whatever the store already recorded stands.
- `plan_changed` says whether `git status` lists anything under `.plan/`: what `tp task done` and
  `tp task approve` warn about when they were not asked to commit it.
"""

import re
import subprocess
from pathlib import Path

from loguru import logger

from .changes import plan_prefix, repository
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git
from .models import Kind, Task

SLUG_MAX = 40
# `git status --porcelain` puts two status letters and a space before each path.
STATUS_WIDTH = 3
OUTPUT_TAIL = 2000
_WORDS = re.compile(r"[a-z0-9]+")
# `{type}` in a template: the Conventional Commit type of each kind, unless `meta.type` names one.
TYPE_META_KEY = "type"
KIND_TYPES: dict[Kind, str] = {
    Kind.milestone: "feat",
    Kind.task: "feat",
    Kind.bug: "fix",
    Kind.chore: "chore",
    Kind.checkpoint: "chore",
}


def slug(title: str) -> str:
    """Return the title in lower case, words joined by `-`, at most `SLUG_MAX` characters.

    A longer title loses whole words from the end; only a first word longer than the limit is cut.

    Args:
        title: The task title to turn into a slug.

    Returns:
        The slug, or `task` when the title holds no letters or digits.
    """
    joined = "-".join(_WORDS.findall(title.lower()))
    if len(joined) <= SLUG_MAX:
        return joined or "task"
    cut = joined[: SLUG_MAX + 1]
    boundary = cut.rfind("-")
    return cut[:boundary] if boundary > 0 else joined[:SLUG_MAX]


def commit_type(task: Task) -> str:
    """Return the task's Conventional Commit type: its `meta.type`, else the one for its kind.

    Args:
        task: The task to name a commit type for.

    Returns:
        The commit type, as lower-case words joined by `-`.
    """
    override = task.meta.get(TYPE_META_KEY)
    words = _WORDS.findall(str(override).lower()) if override is not None else []
    if words:
        return "-".join(words)
    return KIND_TYPES[task.kind]


def fill(template: str, task: Task) -> str:
    """Return `template` with `{id}`, `{slug}`, `{title}` and `{type}` replaced from `task`.

    Args:
        template: Text holding the placeholders.
        task: The task the placeholders are filled from.

    Returns:
        The filled-in text.
    """
    return (
        template
        .replace("{id}", task.id)
        .replace("{slug}", slug(task.title))
        .replace("{title}", task.title)
        .replace("{type}", commit_type(task))
    )


def branch_name(template: str, task: Task) -> str:
    """Return the branch for `task` from `branch_template`.

    Args:
        template: The `branch_template` setting.
        task: The task the branch is for.

    Returns:
        The branch name.
    """
    return fill(template, task)


def _tail(result: subprocess.CompletedProcess[str] | None) -> str:
    """Return the end of git's combined output, or why there is none."""
    if result is None:
        return "git is not installed"
    return (result.stdout + result.stderr).strip()[-OUTPUT_TAIL:]


def git_failed(what: str, result: subprocess.CompletedProcess[str] | None, hint: str) -> TpError:
    """Return `E_GIT` for a git step that failed, with the tail of its output in `details`.

    Args:
        what: The step that failed, phrased to follow "git could not".
        result: What git returned, or None when git is not installed.
        hint: How the caller can fix it.

    Returns:
        The `TpError` to raise.
    """
    output = _tail(result)
    return TpError(
        ErrorCode.E_GIT,
        f"git could not {what}: {output.splitlines()[-1] if output else 'no output'}",
        details={"git_output": output},
        hint=hint,
    )


def require_repository(root: Path, run: Runner) -> Path:
    """Return the repository holding `root`, or raise `E_GIT` outside one.

    Args:
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The repository's top-level directory.

    Raises:
        TpError: `E_GIT` when `root` is not in a git repository.
    """
    top = repository(root, run)
    if top is None:
        raise TpError(
            ErrorCode.E_GIT,
            f"{root} is not in a git repository",
            hint="run it inside the repository, or drop the git flag",
        )
    return top


def dirty_files(top: Path, root: Path, run: Runner = subprocess.run) -> list[str]:
    """Return the changed and untracked files outside `.plan/`, as `git status` lists them.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The paths `git status --porcelain` lists, relative to `top`.

    Raises:
        TpError: `E_GIT` when git cannot read the working tree's status.
    """  # noqa: DOC501, DOC502 - ruff reads `raise git_failed(...)` as a class; it raises TpError
    args = ["status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"]
    result = run_git(top, args, run)
    if result is None or result.returncode != 0:
        what = "read the working tree's status"
        raise git_failed(what, result, "check the repository")
    prefix = plan_prefix(top, root)
    entries = result.stdout.split("\0")
    paths = [entry[STATUS_WIDTH:] for entry in entries if len(entry) > STATUS_WIDTH]
    return sorted(path for path in paths if not path.startswith(prefix))


def plan_changed(top: Path, root: Path, run: Runner = subprocess.run) -> bool:
    """Return True when `git status` lists a change under `.plan/` that git does not ignore.

    False too when git cannot say, so a caller only warning about it never fails on that.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        True when `.plan/` has a change git does not ignore.
    """
    prefix = plan_prefix(top, root)
    args = ["status", "--porcelain", "--untracked-files=all", "--", prefix]
    result = run_git(top, args, run)
    if result is None or result.returncode != 0:
        logger.debug("cannot read the status of {}: {}", prefix, _tail(result))
        return False
    return bool(result.stdout.strip())


def branch_exists(top: Path, name: str, run: Runner = subprocess.run) -> bool:
    """Return True when a local branch called `name` exists.

    Args:
        top: The repository's top-level directory.
        name: The branch name to look for.
        run: Runs git; replaced in tests.

    Returns:
        True when the branch exists locally.
    """
    result = run_git(top, ["rev-parse", "--verify", "-q", f"refs/heads/{name}"], run)
    return result is not None and result.returncode == 0


def create_branch(top: Path, name: str, run: Runner = subprocess.run) -> None:
    """Create the branch `name` from HEAD and switch to it; refuse one that exists.

    Args:
        top: The repository's top-level directory.
        name: The branch to create.
        run: Runs git; replaced in tests.

    Raises:
        TpError: `E_CONFLICT` when the branch exists, or `E_GIT` when git cannot create it.
    """  # noqa: DOC501 - ruff reads `raise git_failed(...)` as a class; it raises TpError
    if branch_exists(top, name, run):
        raise TpError(
            ErrorCode.E_CONFLICT,
            f"branch {name} already exists",
            details={"branch": name},
            hint=f"switch to it with `git switch {name}` and run `tp task start` without --branch",
        )
    result = run_git(top, ["switch", "-c", name], run)
    if result is None or result.returncode != 0:
        what = f"create branch {name}"
        raise git_failed(what, result, "check the branch name and the tree")


def commit_plan(top: Path, root: Path, message: str, run: Runner = subprocess.run) -> str:
    """Stage `.plan/` only and commit it with `message`; return the new commit.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.
        message: The commit message.
        run: Runs git; replaced in tests.

    Returns:
        The new commit's hash, or an empty string when git cannot read HEAD.

    Raises:
        TpError: `E_GIT` when staging or committing fails.
    """  # noqa: DOC501, DOC502 - ruff reads `raise git_failed(...)` as a class; it raises TpError
    prefix = plan_prefix(top, root).rstrip("/")
    added = run_git(top, ["add", "-A", "--", prefix], run)
    if added is None or added.returncode != 0:
        what = "stage .plan/"
        raise git_failed(what, added, "check .plan/ is not ignored by git")
    committed = run_git(top, ["commit", "-m", message, "--", prefix], run)
    if committed is None or committed.returncode != 0:
        hint = "the store change stands; fix the cause and commit .plan/ by hand"
        what = "commit .plan/"
        raise git_failed(what, committed, hint)
    head = run_git(top, ["rev-parse", "HEAD"], run)
    return head.stdout.strip() if head is not None else ""
