"""Where a task's work landed on the main line, found from git when asked, never stored.

A project that squashes or rebases branches into `main` never has the SHA recorded on the branch
(`tp task done --commit-head`) on `main`. Instead, the commit that finishes a task carries a trailer,
`Task: T-0012` (`tp task trailer`), and this module finds it again.

Flow of `load_commit_index`, which makes two git calls whatever the number of tasks:

1. `_read_graph` lists every commit reachable from `main_ref` with its parents
   (`git log --format=%H %P`). `landing_map` walks that graph once, oldest first along the first
   parents, and maps each commit to the first-parent commit of `main_ref` that brought it in: a
   commit on the main line maps to itself, a commit on a merged branch to the merge.
2. `_read_trailers` asks git for only the commits whose message has a line starting with the
   trailer name (`--grep`), and `_trailer_map` reads each one's `Task: ID` lines.

`CommitIndex.merged_in` then answers for one task: a stored `commit` that is reachable from
`main_ref`, as stored, then the main-line commit that brought in each commit carrying the task's
trailer. Outside a git repository, or when `main_ref` does not resolve, there is no index and
callers show nothing.
"""

import dataclasses
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from .models import Task

Runner = Callable[..., subprocess.CompletedProcess[str]]
RECORD_END = "\x1e"
FIELD_END = "\x1f"


@dataclasses.dataclass(frozen=True)
class CommitIndex:
    """The commits reachable from `main_ref`, and which ones carry each task's trailer."""

    main_ref: str
    landing: dict[str, str]
    by_task: dict[str, list[str]]

    def resolve(self, sha: str) -> str | None:
        """Return the full SHA reachable from `main_ref` that `sha` (full or short) names.

        Args:
            sha: A full or abbreviated commit SHA.

        Returns:
            The full SHA, or None when `sha` matches no commit or more than one.
        """
        if sha in self.landing:
            return sha
        prefix = sha.lower()
        found = [full for full in self.landing if full.startswith(prefix)]
        return found[0] if len(found) == 1 else None

    def merged_in(self, task: Task) -> list[str]:
        """Return the main-line commits holding `task`'s work, oldest first, without repeats.

        Args:
            task: The task whose stored commit and trailer commits are looked up.

        Returns:
            The landing commits on `main_ref`; empty when the work has not landed.
        """
        found: list[str] = []
        stored = self.resolve(task.commit) if task.commit else None
        if stored is not None:
            found.append(stored)
        for sha in self.by_task.get(task.id, []):
            landed = self.landing[sha]
            if landed not in found:
                found.append(landed)
        return found


def _git(root: Path, args: list[str], run: Runner) -> subprocess.CompletedProcess[str] | None:
    """Return git's result for `args` run in `root`; None when git is not installed."""
    git = shutil.which("git")
    if git is None:
        logger.debug("git is not on PATH; no commit index")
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


def _read_graph(root: Path, main_ref: str, run: Runner) -> list[tuple[str, list[str]]] | None:
    """Return `(sha, parents)` for every commit reachable from `main_ref`, newest first."""
    result = _git(root, ["log", "--format=%H %P", main_ref, "--"], run)
    if result is None or result.returncode != 0:
        detail = result.stderr.strip() if result is not None else "no git"
        logger.debug("cannot read the history of {} in {}: {}", main_ref, root, detail)
        return None
    graph: list[tuple[str, list[str]]] = []
    for line in result.stdout.splitlines():
        shas = line.split()
        if shas:
            graph.append((shas[0], shas[1:]))
    return graph


def _first_parent_chain(graph: list[tuple[str, list[str]]]) -> list[str]:
    """Return the first-parent chain from the tip (the first commit listed), oldest first."""
    parents = dict(graph)
    chain: list[str] = []
    current: str | None = graph[0][0] if graph else None
    while current is not None:
        chain.append(current)
        first = parents.get(current, [])
        current = first[0] if first else None
    chain.reverse()
    return chain


def _claim(
    start: list[str], owner: str, parents: dict[str, list[str]], landing: dict[str, str]
) -> None:
    """Map every commit reachable from `start` and not yet mapped to `owner`."""
    stack = list(start)
    while stack:
        sha = stack.pop()
        if sha in landing:
            continue
        landing[sha] = owner
        stack.extend(parents.get(sha, []))


def landing_map(graph: list[tuple[str, list[str]]]) -> dict[str, str]:
    """Map each commit to the first-parent commit of the tip that brought it into the history.

    Args:
        graph: `(sha, parents)` pairs, newest first, as `git log --format="%H %P"` lists them.

    Returns:
        A dict from every commit's SHA to the SHA of the first-parent commit that landed it.
    """
    parents = dict(graph)
    landing: dict[str, str] = {}
    for commit in _first_parent_chain(graph):
        landing[commit] = commit
        _claim(parents.get(commit, [])[1:], commit, parents, landing)
    return landing


def _read_trailers(root: Path, trailer: str, main_ref: str, run: Runner) -> str:
    """Return the SHA and message of each commit with a line starting `<trailer>: `.

    `trailer` is a validated token (`Settings.commit_trailer`), so it needs no regex escaping.
    """
    pattern = f"^{trailer}:"
    fmt = f"--format=%H{FIELD_END}%B{RECORD_END}"
    result = _git(root, ["log", fmt, "--extended-regexp", f"--grep={pattern}", main_ref, "--"], run)
    if result is None or result.returncode != 0:
        return ""
    return result.stdout


def trailer_ids(message: str, trailer: str) -> list[str]:
    """Return the task ids named by the `<trailer>: ID` lines of a commit message, in order.

    Args:
        message: The whole commit message.
        trailer: The trailer token, e.g. `Task`.

    Returns:
        The ids, as written.
    """
    line = re.compile(rf"^{re.escape(trailer)}:[ \t]*(\S+)[ \t]*$", re.MULTILINE)
    return line.findall(message)


def _trailer_map(text: str, trailer: str) -> dict[str, list[str]]:
    """Return each task id mapped to the commits whose message has a `<trailer>: ID` line.

    The commits are listed oldest first.
    """
    by_task: dict[str, list[str]] = {}
    for record in reversed(text.split(RECORD_END)):
        sha, _, message = record.strip().partition(FIELD_END)
        for task_id in trailer_ids(message, trailer):
            by_task.setdefault(task_id, []).append(sha)
    return by_task


def load_commit_index(
    root: Path, *, trailer: str, main_ref: str, run: Runner = subprocess.run
) -> CommitIndex | None:
    """Return the commit index for `main_ref`, or None outside git or when it does not resolve.

    Args:
        root: The repo root to run git in.
        trailer: The commit-message trailer token that names a task, e.g. `Task`.
        main_ref: The branch whose history is indexed.
        run: Runs git; replaced in tests.

    Returns:
        The index, or None when git is missing or `main_ref` has no readable history.
    """
    graph = _read_graph(root, main_ref, run)
    if not graph:
        return None
    landing = landing_map(graph)
    by_task = _trailer_map(_read_trailers(root, trailer, main_ref, run), trailer)
    return CommitIndex(main_ref=main_ref, landing=landing, by_task=by_task)


def trailer_line(trailer: str, task_id: str) -> str:
    """Return the commit-message trailer naming `task_id`, e.g. `Task: T-0012`.

    Args:
        trailer: The trailer token, e.g. `Task`.
        task_id: The task id to name.

    Returns:
        The `<trailer>: <task_id>` line.
    """
    return f"{trailer}: {task_id}"
