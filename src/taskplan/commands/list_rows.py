"""What `tp task list --json` writes for each task: a row, a lean task object, or the whole task.

`list_command` (in `query.py`) and `board_list` (in `board.py`, for `--all-projects`) both turn
each listed task into JSON with `listed_data`. The global `--full` wins and writes the whole task,
as 0.9.0 did; else `--full-rows` writes the lean task object (`args.lean_task_data`); else
`task_row` writes the few fields that say what a task is and where it stands.
"""

from typing import Any

from ..models import Owner, Task
from ..transitions import effective_owner
from .args import lean_task_data, task_data


def task_row(task: Task) -> dict[str, Any]:
    """Return the row `tp task list --json` writes for a task by default.

    Args:
        task: The task to report.

    Returns:
        Its `id`, `title`, `kind`, `status`, `parent` and `priority`, and `owner` only when the
        task is the owner's to do (`transitions.effective_owner`).
    """
    row: dict[str, Any] = {
        "id": task.id,
        "title": task.title,
        "kind": str(task.kind),
        "status": str(task.status),
        "parent": task.parent,
        "priority": task.priority,
    }
    if effective_owner(task) is Owner.human:
        row["owner"] = str(Owner.human)
    return row


def listed_data(task: Task, *, full: bool, full_rows: bool) -> dict[str, Any]:
    """Return a listed task as JSON: whole with `--full`, lean with `--full-rows`, else a row.

    Args:
        task: The task to report.
        full: Whether the global `--full` asks for exactly what 0.9.0 wrote.
        full_rows: Whether `--full-rows` asks for task objects in place of rows.

    Returns:
        The task's JSON-ready fields.
    """
    if full:
        return task_data(task)
    if full_rows:
        return lean_task_data(task)
    return task_row(task)
