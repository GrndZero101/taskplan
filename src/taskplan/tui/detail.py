"""Finding the selected task, and the detail panel's text for a row that names none; no Textual.

`selected_at` turns a row key into the task under the cursor, which the action keys and the detail
panel (`detail_view.task_view`) both act on. `no_task_text` is the panel's text when the row names
no task loaded now: that nothing waits, for an empty table, or how to read the row again.
"""

from ..projects import split_qualified
from .data import Snapshot
from .rows import CLOSED_PREFIX
from .selection import Selected

EMPTY = "Nothing waits on you."


def selected_at(snapshot: Snapshot, key: str | None) -> Selected | None:
    """Return the task a row key names, with its project.

    Args:
        snapshot: The loaded projects.
        key: A row key: a qualified task id, `!name` for an unreadable project, or None.

    Returns:
        The task and its project, or None when the key names no task loaded now.
    """
    if key is None or key.startswith(CLOSED_PREFIX):
        return None
    qualified = split_qualified(key)
    project = snapshot.projects.get(qualified.project or "")
    task = project.tasks.get(qualified.id) if project else None
    if project is None or task is None:
        return None
    return Selected(project.name, task, project.tasks, project.unmet)


def no_task_text(key: str | None) -> str:
    """Return the panel's text for row `key`, which names no task loaded now.

    Args:
        key: The row key under the cursor, or None for an empty table.

    Returns:
        `EMPTY` for an empty table; else that the row cannot be read, and that `r` reloads.
    """
    if key is None:
        return EMPTY
    return f"{key.removeprefix(CLOSED_PREFIX)} cannot be read; r reloads"
