"""Atomic file writes: a temp file in the same directory, flushed, then put in place in one step.

`store.py` writes `.plan/` through it, and `repo_ids.py` the id mark in the git directory, which
`store.py` itself depends on; so it lives here, below both.
"""

import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, text: str) -> None:
    """Write `text` to `path` via a temp file in the same directory and an atomic replace.

    Args:
        path: The file to write; its directory is created if missing.
        text: The full new content, written as UTF-8 with LF line endings.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
