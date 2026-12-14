"""Old top-level command names still written in a project's own files, for `tp store old-names`.

The flow: `find_old_names` takes the moves (`aliases.moves`, the one old-to-new map) and builds
`old_name_pattern` from them. It lists the files to read with `project_files` (the instructions
files, then everything under `.claude/` and `scripts/` but the skill tp installs and Claude Code's
worktrees), reads each with `_file_hits`, and adds `_verify_hits` for the tasks' stored verify
commands. Both pass each line to `_line_hits`, which yields one `OldName` per old form on it.

Two kinds of text are skipped because they hold old names on purpose: tp's own marked block in an
instructions file (`_outside_block`), which `tp init --claude --refresh` rewrites, and deny rules
(`Bash(tp ...)`), which keep the old forms denied while the aliases live.
"""

import dataclasses
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from loguru import logger

from .aliases import Move
from .claude_setup import BEGIN_MARKER, END_MARKER
from .models import Task
from .skill_scope import PROJECT_SKILL_DIR

INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md")
SCANNED_DIRS = (".claude", "scripts")
SKIPPED_DIRS = (PROJECT_SKILL_DIR, ".claude/worktrees")
DENY_RULE = "Bash(tp"


@dataclasses.dataclass(frozen=True)
class OldName:
    """One old command name in a project's files: where, and the form that replaces it."""

    path: str
    line: int
    old: str
    new: str


def old_name_pattern(found: Iterable[Move]) -> re.Pattern[str]:
    """Return a pattern for `tp`, any global options, then one of the old top-level names.

    Args:
        found: The moves whose old names to match.

    Returns:
        The pattern; its group 1 is the old name.
    """
    names = sorted((re.escape(move.old) for move in found), key=len, reverse=True)
    return re.compile(rf"\btp(?:\s+--?[a-z][\w-]*)*\s+({'|'.join(names)})(?![\w-])")


def _line_hits(
    where: str, number: int, line: str, pattern: re.Pattern[str], new_by_old: dict[str, str]
) -> Iterator[OldName]:
    """Yield one `OldName` for each old form on `line`, none on a deny rule."""
    if DENY_RULE in line:
        return
    for match in pattern.finditer(line):
        old = match.group(1)
        yield OldName(where, number, f"tp {old}", f"tp {new_by_old[old]}")


def _outside_block(text: str) -> Iterator[tuple[int, str]]:
    """Yield each numbered line of `text` that is not inside tp's marked block."""
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        if BEGIN_MARKER in line:
            inside = True
        if not inside:
            yield number, line
        if END_MARKER in line:
            inside = False


def _is_skipped(path: Path, root: Path) -> bool:
    """Return True for a file under a directory tp writes itself or Claude Code keeps."""
    return any(path.is_relative_to(root / skipped) for skipped in SKIPPED_DIRS)


def project_files(root: Path, instructions_file: str) -> list[Path]:
    """Return the project's files that may name commands: instructions, `.claude/`, `scripts/`.

    Args:
        root: The repo root.
        instructions_file: The instructions file the project configures, relative to `root`.

    Returns:
        The files, instructions files first, each once.
    """
    found: list[Path] = []
    for name in (instructions_file, *INSTRUCTION_FILES):
        path = root / name
        if path.is_file() and path not in found:
            found.append(path)
    for directory in SCANNED_DIRS:
        for path in sorted((root / directory).rglob("*")):
            if path.is_file() and not _is_skipped(path, root):
                found.append(path)
    return found


def _file_hits(
    path: Path, root: Path, pattern: re.Pattern[str], new_by_old: dict[str, str]
) -> list[OldName]:
    """Return the old names in one file, none when it is not UTF-8 text."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        logger.debug("not reading {} for old names, it is not UTF-8 text: {}", path, exc)
        return []
    where = path.relative_to(root).as_posix()
    hits: list[OldName] = []
    for number, line in _outside_block(text):
        hits.extend(_line_hits(where, number, line, pattern, new_by_old))
    return hits


def _verify_hits(
    tasks: Iterable[Task], pattern: re.Pattern[str], new_by_old: dict[str, str]
) -> list[OldName]:
    """Return the old names in the tasks' stored verify commands, as `T-0001 verify`."""
    hits: list[OldName] = []
    for task in tasks:
        if not task.verify:
            continue
        where = f"{task.id} verify"
        for number, line in enumerate(task.verify.splitlines(), start=1):
            hits.extend(_line_hits(where, number, line, pattern, new_by_old))
    return hits


def find_old_names(
    root: Path, tasks: Iterable[Task], found: list[Move], instructions_file: str = "CLAUDE.md"
) -> list[OldName]:
    """Return every old command name in the project's files and stored verify commands.

    Args:
        root: The repo root.
        tasks: The store's tasks, whose verify commands are read.
        found: The moves, from `aliases.moves`: the old-to-new map.
        instructions_file: The instructions file the project configures, relative to `root`.

    Returns:
        One `OldName` per old form found: files in path order, then verify commands.
    """
    if not found:
        return []
    pattern = old_name_pattern(found)
    new_by_old = {move.old: move.new for move in found}
    hits: list[OldName] = []
    for path in project_files(root, instructions_file):
        hits.extend(_file_hits(path, root, pattern, new_by_old))
    hits.extend(_verify_hits(tasks, pattern, new_by_old))
    return hits
