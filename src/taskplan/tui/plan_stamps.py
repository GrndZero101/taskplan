"""Stamps of each project's plan files, so `tp ui` can tell which projects changed since it read them.

The flow: `project_roots` lists the root of every project a snapshot holds, readable or not.
`take_stamps` stats each root's `.plan/events.jsonl` and `.plan/tasks.jsonl` (`_file_stamp`), and
`changed_projects` compares two sets of stamps. `NavApp.poll_plans` takes stamps on an interval
and reads again only the projects whose stamps moved. A stat is cheap and works the same on Windows,
POSIX and network shares, where file-change notifications are unreliable or absent.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from .data import Snapshot

PLAN_FILES = ("events.jsonl", "tasks.jsonl")


class FileStamp(NamedTuple):
    """One file's modification time and size; None for a file that cannot be stat'ed."""

    mtime_ns: int
    size: int


type ProjectStamp = tuple[FileStamp | None, ...]


def project_roots(snapshot: Snapshot) -> dict[str, Path]:
    """Return the root of every project in `snapshot`, the unreadable ones with a root included.

    Args:
        snapshot: The loaded projects.

    Returns:
        Each project's name mapped to its root.
    """
    roots = {name: project.root for name, project in snapshot.projects.items()}
    for closed in snapshot.closed:
        if closed.root is not None:
            roots[closed.name] = closed.root
    return roots


def _file_stamp(path: Path) -> FileStamp | None:
    """Return `path`'s stamp, or None when it is missing or cannot be stat'ed."""
    try:
        status = path.stat()
    except OSError:
        return None
    return FileStamp(status.st_mtime_ns, status.st_size)


def take_stamps(roots: Mapping[str, Path]) -> dict[str, ProjectStamp]:
    """Return the stamps of each project's plan files.

    Args:
        roots: Each project's name mapped to its root.

    Returns:
        Each project's name mapped to one stamp per file in `PLAN_FILES`.
    """
    stamps: dict[str, ProjectStamp] = {}
    for name, root in roots.items():
        plan = root / ".plan"
        stamps[name] = tuple(_file_stamp(plan / file) for file in PLAN_FILES)
    return stamps


def changed_projects(
    before: Mapping[str, ProjectStamp], after: Mapping[str, ProjectStamp]
) -> list[str]:
    """Return the projects in `after` whose stamps differ from `before`, sorted by name.

    Args:
        before: The stamps when the projects were last read.
        after: The stamps now.

    Returns:
        The names of the projects to read again; one missing from `before` counts as changed.
    """
    return sorted(name for name, stamp in after.items() if before.get(name) != stamp)
