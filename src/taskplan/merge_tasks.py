"""The three-way merge of `tasks.jsonl`, task by task, written exactly as the store writes it.

Flow of `merge_tasks_text`: each side's text is checked line by line as tasks (`store.parse_tasks`,
which names a bad line) and indexed by id as raw JSON objects (`_raw_tasks`). `find_collisions`
lists the ids both sides added with different content; any such id stops the merge with
`collision_error`, which names the fix, `tp store renumber ID` on the incoming branch. Otherwise each id
of the three sides goes through `merge_task`:

- added on one side only, or alike on both: kept;
- deleted on one side: gone when the other side left it as the base had it, kept when it changed;
- held by both sides: `merge_fields.merge_fields`, field by field against the base.

The merged objects are validated as `Task`s (`_validated`) and serialized by
`store.serialize_tasks`, so a merge that changes nothing gives back the same bytes.
"""

import json
from pathlib import Path

from pydantic import ValidationError

from .errors import ErrorCode, TpError
from .merge_fields import FieldsMerge, RawTask, merge_fields
from .merge_sides import MergedFile, Sides
from .models import Task, id_sort_key
from .store import parse_tasks, serialize_tasks


def merge_tasks_text(texts: Sides[str], sources: Sides[Path]) -> MergedFile:
    """Merge three versions of `tasks.jsonl`.

    Args:
        texts: The file's text in the base, ours and theirs.
        sources: Where each text came from, named in an error.

    Returns:
        The merged file text, sorted by id, with the number of tasks and the ids whose fields the
        merge decided.

    Raises:
        TpError: `E_CONFLICT` when both sides added a different task under one id, or a merged
            task is not valid; `E_CORRUPT` when a side holds a line that is not a task.
    """  # noqa: DOC501, DOC502 - ruff reads `raise collision_error(...)` as a class; it's TpError
    tasks = Sides(*(_raw_tasks(text, source) for text, source in zip(texts, sources, strict=True)))
    collisions = find_collisions(tasks)
    if collisions:
        raise collision_error(collisions)
    merged: list[Task] = []
    decided: list[str] = []
    for task_id in sorted({*tasks.base, *tasks.ours, *tasks.theirs}, key=id_sort_key):
        versions = Sides(
            tasks.base.get(task_id), tasks.ours.get(task_id), tasks.theirs.get(task_id)
        )
        result = merge_task(versions)
        if result is None:
            continue
        merged.append(_validated(task_id, result.task))
        if result.decided:
            decided.append(task_id)
    return MergedFile(text=serialize_tasks(merged), lines=len(merged), decided=decided)


def find_collisions(tasks: Sides[dict[str, RawTask]]) -> list[str]:
    """Return the ids the base lacks and both sides added with different content, in id order.

    Args:
        tasks: Each side's tasks, by id, as raw JSON objects.

    Returns:
        The colliding ids; the same task added alike on both sides is no collision.
    """
    collisions: list[str] = []
    for task_id, ours in tasks.ours.items():
        theirs = tasks.theirs.get(task_id)
        added_on_both = task_id not in tasks.base and theirs is not None
        if added_on_both and ours != theirs:
            collisions.append(task_id)
    return sorted(collisions, key=id_sort_key)


def collision_error(ids: list[str]) -> TpError:
    """Return the error for ids both sides added with different content, naming the fix.

    Args:
        ids: The colliding ids.

    Returns:
        An `E_CONFLICT` error that names each id and `tp store renumber` for it.
    """
    commands = " and ".join(f"`tp store renumber {task_id}`" for task_id in ids)
    return TpError(
        ErrorCode.E_CONFLICT,
        f"both branches added a different task as {', '.join(ids)}",
        details={"ids": ids},
        hint=f"on the incoming branch run {commands}, commit, and merge again",
    )


def merge_task(versions: Sides[RawTask | None]) -> FieldsMerge | None:
    """Merge three versions of one task, any of which may be missing.

    Args:
        versions: The task in the base, ours and theirs; None where a side does not hold it.

    Returns:
        The merged task, or None when it is deleted: gone from one side and unchanged, or gone,
        on the other.
    """
    base, ours, theirs = versions
    if ours is not None and theirs is not None:
        if base is None or ours == theirs:
            return FieldsMerge(task=ours, decided=[])
        return merge_fields(Sides(base, ours, theirs))
    survivor = ours if ours is not None else theirs
    if survivor is None or survivor == base:
        return None
    return FieldsMerge(task=survivor, decided=[])


def _raw_tasks(text: str, source: Path) -> dict[str, RawTask]:
    """Return a side's tasks by id as raw JSON objects, once every line is a valid task."""
    parse_tasks(text, source)
    tasks: dict[str, RawTask] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        tasks[raw["id"]] = raw
    return tasks


def _validated(task_id: str, raw: RawTask) -> Task:
    """Return a merged task as a `Task`.

    Raises:
        TpError: `E_CONFLICT` when the two sides' changes together make an invalid task.
    """
    try:
        return Task.model_validate(raw)
    except ValidationError as exc:
        raise TpError(
            ErrorCode.E_CONFLICT,
            f"the two branches' changes to {task_id} cannot be combined: {exc}",
            details={"id": task_id},
            hint="resolve .plan/tasks.jsonl by taking one side, then redo the other's change with tp",
        ) from exc
