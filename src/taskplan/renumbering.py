"""Giving a task a fresh id inside a transaction, and rewriting every task that names the old one.

Two branches may each add a task under one id; the merge driver refuses that (`merge_tasks.py`)
and asks for `tp store renumber ID` on the incoming branch. Flow of `renumber`: it looks the task up
(`Transaction.get`, `E_NOT_FOUND`), raises the clone's id mark past every id its branches,
remote-tracking refs and worktrees hold (`catch_up_ids`), takes the next free id of the task's own
prefix (`Transaction.allocate_id`, numbered per clone), and moves the task there with a note naming the
old id (`_moved`), recording one `renumber` event. It then rewrites each other task that names
the old id (`rewrite_references`, field by field in `reference_changes`): `parent`, `depends_on`,
`replaced_by` and a parked task's `parked.from_parent`, one event per task changed.

Everything here changes only the transaction's tasks; the files that name the task outside
`tasks.jsonl` (its events, docs, local verify output) are rewritten by `renumber_files.py`.
"""

import dataclasses
from datetime import datetime
from pathlib import PurePosixPath

from .models import ID_PATTERN, Note, Task, id_sort_key
from .repo_ids import CloneIds, IdSource
from .store import Transaction, changed_fields

RENUMBER_ACTION = "renumber"


@dataclasses.dataclass(frozen=True)
class Renumbered:
    """A task before and after its move to a fresh id, and the other tasks rewritten to follow."""

    before: Task
    task: Task
    rewritten: list[str]

    @property
    def old(self) -> str:
        """Return the id the task had."""
        return self.before.id

    @property
    def new(self) -> str:
        """Return the id the task has now."""
        return self.task.id


def renumber_note(old_id: str) -> str:
    """Return the note a renumbered task carries, naming the id it had.

    Args:
        old_id: The id the task had.

    Returns:
        The note's text.
    """
    return f"renumbered from {old_id}: commit trailers written before still name {old_id}"


def id_prefix(task_id: str) -> str:
    """Return the prefix of a valid id: `T` for `T-0092`.

    Args:
        task_id: A task id, such as `T-0092`.

    Returns:
        The letters before the dash.

    Raises:
        ValueError: When `task_id` is not an id.
    """
    match = ID_PATTERN.match(task_id)
    if match is None:
        msg = f"{task_id!r} is not a task id; ids look like T-0001"
        raise ValueError(msg)
    return match["prefix"]


def _swapped(ids: list[str], old_id: str, new_id: str) -> list[str]:
    """Return `ids` with `old_id` replaced by `new_id` where it stood."""
    swapped: list[str] = []
    for item in ids:
        swapped.append(new_id if item == old_id else item)
    return swapped


def _moved_output(task: Task, new_id: str) -> dict[str, object]:
    """Return the change to `last_verify` naming the local output file after `new_id`, if any."""
    result = task.last_verify
    if result is None or result.output_file is None:
        return {}
    current = PurePosixPath(result.output_file)
    if current.stem != task.id:
        return {}
    renamed = current.with_name(f"{new_id}{current.suffix}").as_posix()
    return {"last_verify": result.model_copy(update={"output_file": renamed})}


def _moved(task: Task, new_id: str, stamp: datetime) -> Task:
    """Return `task` as `new_id`, with a note naming its old id and its output file renamed."""
    changes: dict[str, object] = {
        "id": new_id,
        "notes": [*task.notes, Note(ts=stamp, text=renumber_note(task.id))],
        "updated_at": stamp,
    }
    changes.update(_moved_output(task, new_id))
    return task.updated(changes)


def reference_changes(task: Task, old_id: str, new_id: str) -> dict[str, object]:
    """Return the fields of `task` that name `old_id`, rewritten to name `new_id`.

    Args:
        task: A task that may refer to the renumbered one.
        old_id: The id the renumbered task had.
        new_id: The id it has now.

    Returns:
        The changed fields by name; empty when `task` does not name `old_id`.
    """
    changes: dict[str, object] = {}
    if task.parent == old_id:
        changes["parent"] = new_id
    if old_id in task.depends_on:
        changes["depends_on"] = _swapped(task.depends_on, old_id, new_id)
    if old_id in task.replaced_by:
        changes["replaced_by"] = _swapped(task.replaced_by, old_id, new_id)
    if task.parked is not None and task.parked.from_parent == old_id:
        changes["parked"] = task.parked.model_copy(update={"from_parent": new_id})
    return changes


def rewrite_references(tx: Transaction, old_id: str, new_id: str, stamp: datetime) -> list[str]:
    """Rewrite every task that names `old_id` to name `new_id`, one event each.

    Args:
        tx: The open transaction holding the tasks.
        old_id: The id the renumbered task had.
        new_id: The id it has now; the task itself is skipped.
        stamp: The time stamped as each rewritten task's `updated_at`.

    Returns:
        The ids of the tasks rewritten, in id order.
    """
    rewritten: list[str] = []
    for task_id in sorted(tx.tasks, key=id_sort_key):
        if task_id == new_id:
            continue
        task = tx.tasks[task_id]
        changes = reference_changes(task, old_id, new_id)
        if not changes:
            continue
        tx.replace(task.updated({**changes, "updated_at": stamp}), RENUMBER_ACTION)
        rewritten.append(task_id)
    return rewritten


def catch_up_ids(ids: IdSource) -> None:
    """Raise a clone's id mark past every id its refs and worktrees hold, before allocating.

    A renumber is the fix for a collision, which happens only when the other side's ids came from
    another clone, so this clone's mark does not know them yet. Only a source numbering ids per
    clone (`CloneIds`) has a mark to raise; any other is left alone.

    Args:
        ids: The transaction's id source.
    """
    if isinstance(ids, CloneIds):
        ids.catch_up()


def renumber(tx: Transaction, old_id: str) -> Renumbered:
    """Move the task `old_id` to the next free id of its prefix and rewrite what names it.

    Args:
        tx: The open transaction holding the tasks.
        old_id: The id of the task to move.

    Returns:
        The task before and after, and the ids of the other tasks rewritten.

    Raises:
        TpError: `E_NOT_FOUND` when no task has `old_id`.
    """  # noqa: DOC502 - raised by `tx.get`
    task = tx.get(old_id)
    catch_up_ids(tx.ids)
    new_id = tx.allocate_id(id_prefix(old_id))
    stamp = tx.now()
    moved = _moved(task, new_id, stamp)
    before, after = changed_fields(task.model_dump(mode="json"), moved.model_dump(mode="json"))
    if tx.redact is not None:
        before, after = tx.redact(before), tx.redact(after)
    del tx.tasks[old_id]
    tx.tasks[new_id] = moved
    tx.record(RENUMBER_ACTION, new_id, before, after)
    rewritten = rewrite_references(tx, old_id, new_id, stamp)
    return Renumbered(before=task, task=moved, rewritten=rewritten)
