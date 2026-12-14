"""Finish a branch: consolidate it, gate it, and merge it into `main` the way this project requires.

The `git-workflow` skill describes the rules; this script carries them out, so the steps are run
rather than remembered. Run it from the branch being finished:

    uv run python tools/finish_branch.py "feat(geo): add coordinate lookup"
    uv run python tools/finish_branch.py --keep-commits "feat(geo): add lookup and caching"
    uv run python tools/finish_branch.py --no-merge "fix(cli): exit 2 on a bad flag"

**Default — squash.** The branch's commits are squashed onto a new branch cut from the current
`main`, committed there with MESSAGE as the subject and the squashed commits' bodies below it, and
merged into `main` with `--no-ff` and the same subject. Both branches are then deleted. A branch that is already one commit on top of `main` is merged as
it is, and MESSAGE may be omitted to reuse its subject.

**`--keep-commits` — rebase in place**, for a branch that genuinely holds more than one change.
`fixup!` commits are folded in with an autosquash rebase, and the branch is merged with
`--no-ff --log`, so the body lists the commits that arrived.

**Every path is checked here, not by the git hooks.** Before anything reaches `main`,
`prek run --all-files` and the test suite run on the branch's tip, and the commit-message check
runs on every message it will add. The hooks cannot be trusted with this: a commit made while the
shims were missing ran none of them, a rebase runs none, and nothing about the commit shows it.
Nor would anything else run the tests: the gate does not, and the stop gate sees nothing once the
branch is merged. `--no-tests` skips them where the gate already runs them, as in the template
repository, whose gate is its generation suite.

**`--no-merge`** stops before touching `main`, leaving the checked branch for review.

Nothing is lost on failure. The original branch is never rewritten on the default path, and on
any failure the script returns to it and says what to do next. Exit 0 when merged (or ready, with
`--no-merge`), 1 when a step failed, 2 on a usage error.
"""

import argparse
import dataclasses
import sys
from pathlib import Path

from gate import GateResult, Runner, run_subprocess
from hook_payload import find_repo_root
from stop_gate import TEST_COMMAND, clip_tail, run_tests

USAGE = 2
FAILED = 1
# `git status --porcelain` marks a file modified after it was staged with `M` in the second
# column: what a commit hook that reformats leaves behind when it aborts the commit.
REWRITTEN_AFTER_STAGING = "M"
SQUASH_SUFFIX = "-squashed"
MESSAGE_FILE = "FINISH_BRANCH_MSG"


class FinishError(Exception):
    """A step failed. The message says what happened and what to do next."""


@dataclasses.dataclass(frozen=True)
class Plan:
    """What the script will do, settled before anything changes."""

    root: Path
    branch: str
    base: str
    message: str
    commits: int
    on_base_tip: bool


def _git(runner: Runner, root: Path, *args: str) -> GateResult:
    """Run one git command in `root`.

    Args:
        runner: Executes the command.
        root: The directory to run in.
        *args: The arguments after `git`.

    Returns:
        The command's result.
    """
    return runner(["git", *args], root)


def _require(result: GateResult, what: str) -> str:
    """Return `result`'s output, or raise naming `what` failed and why.

    Args:
        result: The command's result.
        what: A short name for the step, used in the error.

    Returns:
        The output of a command that ran and exited 0.

    Raises:
        FinishError: When the command did not run or exited non-zero.
    """
    if result.ran and result.code == 0:
        return result.output
    msg = f"{what} failed:\n{result.output}"
    raise FinishError(msg)


def plan(root: Path, base: str, message: str | None, runner: Runner) -> Plan:
    """Check the starting state and settle the merge message, changing nothing.

    Args:
        root: The repository root.
        base: The branch to merge into.
        message: The merge subject, or None to reuse a one-commit branch's subject.
        runner: Executes the git commands.

    Returns:
        The settled plan.

    Raises:
        FinishError: When on `base` or detached, the tree is dirty, nothing is ahead of `base`,
            or several commits come with no message.
    """
    branch = _require(_git(runner, root, "branch", "--show-current"), "reading the branch")
    if not branch or branch == base:
        msg = f"run this from the branch being finished, not {branch or 'a detached HEAD'}"
        raise FinishError(msg)
    status = _require(_git(runner, root, "status", "--porcelain"), "reading the tree")
    if status:
        raise FinishError(dirty_tree_message(branch, status))
    count = _require(_git(runner, root, "rev-list", "--count", f"{base}..HEAD"), "counting")
    commits = int(count)
    if commits == 0:
        msg = f"{branch} has no commits that are not already on {base}; nothing to finish"
        raise FinishError(msg)
    fork = _require(_git(runner, root, "merge-base", base, "HEAD"), "finding the fork point")
    tip = _require(_git(runner, root, "rev-parse", base), f"reading {base}")
    if message is None:
        if commits != 1:
            msg = f'{branch} has {commits} commits; pass the merge message, e.g. "feat(x): ..."'
            raise FinishError(msg)
        message = _require(_git(runner, root, "log", "-1", "--format=%s"), "reading the subject")
    return Plan(root, branch, base, message, commits, on_base_tip=fork == tip)


def dirty_tree_message(branch: str, status: str) -> str:
    """Say what is uncommitted, and how to carry on.

    A file staged and then modified usually means a commit hook reformatted it and aborted the
    commit, which a quiet commit's output easily hides.

    Args:
        branch: The branch being finished.
        status: The `git status --porcelain` output.

    Returns:
        The message, with the advice and then each changed file.
    """
    lines = status.splitlines()
    rewritten = [line for line in lines if line[:1] not in {" ", "?"} and line[1:2] == "M"]
    if rewritten:
        advice = (
            "a commit hook reformatted staged files, so the last commit did not happen. "
            "`git add -A`, commit again, then run this again"
        )
    else:
        advice = (
            f"commit it on {branch} (`git add -A` and `git commit`; the squash folds it in) or "
            "stash it, then run this again"
        )
    listing = "\n".join(f"  {line}" for line in lines)
    return f"the tree is not clean: {advice}.\n{listing}"


def _restore(target: Plan, runner: Runner, scratch: str) -> None:
    """Abandon `scratch` and return to the original branch, which was never changed.

    Args:
        target: The plan whose branch to return to.
        runner: Executes the git commands.
        scratch: The temporary branch to delete.
    """
    _git(runner, target.root, "reset", "--hard", "--quiet")
    _git(runner, target.root, "switch", "--quiet", target.branch)
    _git(runner, target.root, "branch", "-D", scratch)


def _prose(body: str, trailers: str) -> list[str]:
    """Return the paragraphs of `body`, less its closing trailer block if git found one.

    Args:
        body: A commit's message body.
        trailers: That commit's trailers as git parsed them.

    Returns:
        The non-empty paragraphs, in order.
    """
    paragraphs = [part.strip() for part in body.split("\n\n") if part.strip()]
    trailer_lines = {line.strip() for line in trailers.splitlines()}
    if paragraphs and trailer_lines:
        last = {line.strip() for line in paragraphs[-1].splitlines()}
        if last <= trailer_lines:
            paragraphs.pop()
    return paragraphs


def squashed_message(target: Plan, runner: Runner) -> str:
    """Return MESSAGE, then the prose of every commit being squashed, then their trailers.

    A paragraph that several commits repeat appears once, and each trailer (`Co-Authored-By:`)
    once, in the last paragraph, which is the only place git reads trailers from.

    Args:
        target: The plan whose commits are squashed.
        runner: Executes the git commands.

    Returns:
        The full commit message.
    """
    span = f"{target.base}..{target.branch}"
    shas = _require(_git(runner, target.root, "rev-list", "--reverse", span), "listing")
    paragraphs: list[str] = []
    trailers: list[str] = []
    for sha in shas.splitlines():
        body = _require(_git(runner, target.root, "log", "-1", "--format=%b", sha), "reading")
        found = _git(runner, target.root, "log", "-1", "--format=%(trailers:only)", sha)
        found_trailers = _require(found, f"reading {sha}'s trailers")
        paragraphs.extend(_prose(body, found_trailers))
        trailers.extend(found_trailers.splitlines())
    closing = "\n".join(dict.fromkeys(trailers))
    sections = [target.message, *dict.fromkeys(paragraphs), closing]
    return "\n\n".join(section for section in sections if section)


def squash(target: Plan, runner: Runner) -> str:
    """Return the branch to merge, holding the whole change as one commit.

    A branch that is already one commit on the base tip is returned as it is.

    Args:
        target: The plan to carry out.
        runner: Executes the git commands.

    Returns:
        The name of the branch to merge: the original, or the new squashed one.

    Raises:
        FinishError: When `base` has moved and conflicts, or the squashed commit fails.
    """
    if target.commits == 1 and target.on_base_tip:
        return target.branch
    message = squashed_message(target, runner)
    scratch = f"{target.branch}{SQUASH_SUFFIX}"
    _require(
        _git(runner, target.root, "switch", "--quiet", "-c", scratch, target.base), "branching"
    )
    merged = _git(runner, target.root, "merge", "--squash", target.branch)
    if merged.code != 0:
        _restore(target, runner, scratch)
        msg = (
            f"{target.base} has moved and conflicts with {target.branch}. On {target.branch}, run "
            f"`git rebase {target.base}`, resolve the conflicts there, then run this again.\n"
            f"{merged.output}"
        )
        raise FinishError(msg)
    # `--no-verify` because `verify` gates this commit next, on every path; letting the hooks run
    # here too would gate the same tree twice.
    committed = _git(runner, target.root, "commit", "--quiet", "--no-verify", "-m", message)
    if committed.code != 0:
        _restore(target, runner, scratch)
        msg = f"the squashed commit failed, so nothing was merged.\n{committed.output}"
        raise FinishError(msg)
    return scratch


def rebase_in_place(target: Plan, runner: Runner) -> str:
    """Fold `fixup!` commits in. The rebase runs no hook, so `verify` must follow.

    Args:
        target: The plan to carry out.
        runner: Executes the git commands.

    Returns:
        The name of the branch to merge, which is the original.

    Raises:
        FinishError: When the autosquash rebase stops; it is aborted first.
    """
    # `-i` with a no-op sequence editor applies the autosquash order without stopping to ask.
    autosquash = ("-c", "sequence.editor=true", "rebase", "-i", "--autosquash", target.base)
    rebased = _git(runner, target.root, *autosquash)
    if rebased.code != 0:
        _git(runner, target.root, "rebase", "--abort")
        msg = f"the autosquash rebase stopped; it has been aborted.\n{rebased.output}"
        raise FinishError(msg)
    return target.branch


def _messages(target: Plan, runner: Runner) -> list[str]:
    """Return every message merging HEAD adds to the base: each commit's, then the merge's own.

    Args:
        target: The plan being finished.
        runner: Executes the git commands.

    Returns:
        The distinct messages, oldest commit first.
    """
    shas = _require(
        _git(runner, target.root, "rev-list", "--reverse", f"{target.base}..HEAD"), "listing"
    )
    messages = []
    for sha in shas.splitlines():
        body = _git(runner, target.root, "log", "-1", "--format=%B", sha)
        messages.append(_require(body, f"reading {sha}'s message"))
    messages.append(target.message)
    return list(dict.fromkeys(messages))


def _check_message(target: Plan, runner: Runner, path: Path, message: str) -> None:
    """Run the commit-msg stage on `message`, as git would, by way of the file at `path`.

    Args:
        target: The plan being finished.
        runner: Executes the prek command.
        path: Where to write the message for the check to read.
        message: The commit message to check.

    Raises:
        FinishError: When the message check rejects `message`.
    """
    path.write_text(f"{message}\n", encoding="utf-8")
    stage = ("--stage", "commit-msg", "--commit-msg-filename", str(path))
    checked = runner(["prek", "run", "--quiet", *stage], target.root)
    if checked.ran and checked.code == 0:
        return
    subject = message.splitlines()[0]
    msg = (
        f"the message check rejected {subject!r}; reword it as `type(scope): summary` "
        f"(git rebase -i {target.base} for a commit, or pass a new MESSAGE).\n{checked.output}"
    )
    raise FinishError(msg)


def verify(target: Plan, runner: Runner, *, tests: bool) -> None:
    """Run the full gate and the tests on HEAD, and the message check on every message it adds.

    The git hooks would do the gate only if every shim is installed, and a missing shim is silent.

    Args:
        target: The plan being finished.
        runner: Executes the gate and the tests.
        tests: Whether to run the test suite.

    Raises:
        FinishError: When the gate, the tests or a message check fails.
    """
    gate = runner(["prek", "run", "--quiet", "--all-files"], target.root)
    if not gate.ran or gate.code != 0:
        msg = f"the full gate failed; fix it on {target.branch} and run this again.\n{gate.output}"
        raise FinishError(msg)
    suite = run_tests(target.root, runner) if tests else None
    if suite is not None and (not suite.ran or suite.code != 0):
        msg = (
            f"the tests failed ({' '.join(TEST_COMMAND)}); fix them on {target.branch} and run "
            f"this again.\n{clip_tail(suite.output)}"
        )
        raise FinishError(msg)
    found = _git(runner, target.root, "rev-parse", "--git-path", MESSAGE_FILE)
    path = target.root / _require(found, "locating the git directory")
    for message in _messages(target, runner):
        _check_message(target, runner, path, message)


def merge(target: Plan, source: str, runner: Runner, *, log: bool) -> str:
    """Merge `source` into the base with `--no-ff`, delete the finished branches, return the sha.

    Args:
        target: The plan being finished.
        source: The branch to merge.
        runner: Executes the git commands.
        log: Whether to list the arriving commits in the merge body.

    Returns:
        The short sha of the merge commit.

    Raises:
        FinishError: When the merge is refused; it is aborted and `source` is checked out again.
    """
    _require(
        _git(runner, target.root, "switch", "--quiet", target.base), f"switching to {target.base}"
    )
    command = [
        "merge",
        "--no-ff",
        "--quiet",
        "-m",
        target.message,
        *(["--log"] if log else []),
        source,
    ]
    merged = _git(runner, target.root, *command)
    if merged.code != 0:
        _git(runner, target.root, "merge", "--abort")
        _git(runner, target.root, "switch", "--quiet", source)
        msg = (
            f"the merge into {target.base} was refused; you are back on {source}.\n{merged.output}"
        )
        raise FinishError(msg)
    for name in dict.fromkeys([source, target.branch]):
        _git(runner, target.root, "branch", "-D", name)
    return _require(_git(runner, target.root, "rev-parse", "--short", "HEAD"), "reading the merge")


def _build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser.

    Returns:
        The parser, with the message, `--keep-commits`, `--no-merge`, `--base` and `--no-tests`.
    """
    parser = argparse.ArgumentParser(
        prog="finish_branch",
        description="Consolidate the current branch, gate it, and merge it into main.",
    )
    parser.add_argument(
        "message",
        nargs="?",
        help="the merge subject, a Conventional Commit summary; optional for a one-commit branch",
    )
    parser.add_argument(
        "--keep-commits",
        action="store_true",
        help="rebase in place, folding fixups, instead of squashing to one commit",
    )
    parser.add_argument(
        "--no-merge", action="store_true", help="stop before main, leaving the branch for review"
    )
    parser.add_argument("--base", default="main", help="the branch to merge into (default: main)")
    parser.add_argument(
        "--no-tests",
        action="store_true",
        help="skip the test suite, where the gate runs it already",
    )
    return parser


def finish(args: argparse.Namespace, root: Path, runner: Runner) -> str:
    """Carry out the whole procedure and return what to tell the user.

    Args:
        args: The parsed command line.
        root: The repository root.
        runner: Executes the git, prek and test commands.

    Returns:
        A one-line summary of what was merged, or what is ready to merge.

    Raises:
        FinishError: When `--keep-commits` has no message, or a step fails.
    """
    if args.keep_commits and args.message is None:
        msg = "--keep-commits needs a merge message that summarises the whole branch"
        raise FinishError(msg)
    target = plan(root, args.base, args.message, runner)
    source = rebase_in_place(target, runner) if args.keep_commits else squash(target, runner)
    try:
        verify(target, runner, tests=not args.no_tests)
    except FinishError:
        if source != target.branch:
            _restore(target, runner, source)
        raise
    if args.no_merge:
        return f"{source} is ready to merge into {target.base} as {target.message!r}"
    sha = merge(target, source, runner, log=args.keep_commits)
    return f"merged into {target.base} as {sha}: {target.message}"


def main(argv: list[str] | None = None, runner: Runner = run_subprocess) -> int:
    """Entry point. Returns an exit code; never calls sys.exit itself.

    Args:
        argv: The command-line arguments, or None to read `sys.argv`.
        runner: Executes the git, prek and test commands.

    Returns:
        0 when merged or ready, `FAILED` when a step failed, `USAGE` outside a repository.
    """
    args = _build_parser().parse_args(argv)
    root = find_repo_root()
    if root is None:
        sys.stderr.write("finish_branch: not inside a git repository\n")
        return USAGE
    try:
        summary = finish(args, root, runner)
    except FinishError as exc:
        sys.stderr.write(f"finish_branch: {exc}\n")
        return FAILED
    sys.stdout.write(f"{summary}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
