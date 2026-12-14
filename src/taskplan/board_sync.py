"""Keep a board file, such as TODO.md, in step with the store.

With `board_file` set in `.plan/config.toml`, `Runtime.store` passes the store a `BoardSync` as its
`on_commit` callback. The store calls it under its lock after every transaction that changed a
task, so the file always matches `tasks.jsonl`: before a verify command runs, after `tp task done`, and
when a commit hook compares the two. The board is rendered as `tp store export board --no-timestamp`
would render it, and written only when its text changed.

A board that cannot be written is logged, not raised: the store change has already been written,
and failing the command would report a change that did happen as one that did not.
"""

import dataclasses
from collections.abc import Mapping
from pathlib import Path

from loguru import logger

from .models import Task
from .render.markdown import ExportOptions, NotesMode, board_markdown
from .store import atomic_write_text


def write_if_changed(path: Path, text: str) -> bool:
    """Write `text` to `path` atomically unless it already holds exactly that; True if written.

    Args:
        path: The file to write.
        text: What it should hold.

    Returns:
        `True` when the file was written, `False` when it already held `text`.
    """
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    atomic_write_text(path, text)
    return True


@dataclasses.dataclass(frozen=True)
class BoardSync:
    """Re-render the board at `path` from the tasks; the store's `on_commit` callback."""

    path: Path
    options: ExportOptions

    def __call__(self, tasks: Mapping[str, Task]) -> None:
        """Write the board for `tasks`, logging (not raising) a failure to write it."""
        text = board_markdown(tasks, self.options)
        try:
            written = write_if_changed(self.path, text)
        except OSError as exc:
            logger.exception("could not update the board file {}: {}", self.path, exc)
            return
        if written:
            logger.debug("updated the board file {}", self.path)


def board_sync(root: Path, board_file: str, notes: str) -> BoardSync | None:
    """Return the sync for `board_file` (relative to `root`), or None when it is not set.

    Args:
        root: The repo root, which the board file is relative to and which names the project.
        board_file: The board file's path under `root`; empty when no board is kept.
        notes: How the board shows notes, a `NotesMode` value.

    Returns:
        The `on_commit` callback, or `None` when `board_file` is empty.
    """
    if not board_file:
        return None
    options = ExportOptions(project=root.name, notes=NotesMode(notes), exported_at=None)
    return BoardSync(path=root / board_file, options=options)
