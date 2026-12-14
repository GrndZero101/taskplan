"""`tp task edit`: changing a task's fields other than its status.

`TaskEdit` holds what the flags asked for; `apply_edit` turns it into a dict of changes
(`_scalar_changes`, `_parent_changes`, then `_list_changes`), validates the result, checks a new
parent with the same rules as `tp task add` (`creating.check_parent`), rejects a new dependency that
would form a cycle or is parked (`parked.refuse_parked_dependencies`), and records the change.
Moving a task keeps its id and its history; a parked task moves only through `tp plan unpark`.

Removing a dependency on an open checkpoint would let the task past it, and adding an allowed
path lifts a path rule's protection, so each needs a person at a terminal, like `tp task approve`
(`at_terminal`, see `terminal.py`). Removing an allowed path only tightens the rules.
"""

import dataclasses
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from .creating import check_owner, check_parent
from .errors import ErrorCode, TpError
from .graph import ensure_acyclic
from .models import CLOSED, Kind, Owner, Task, normalize_glob, utc_now
from .parked import is_parked, refuse_parked_dependencies
from .refs import without
from .store import Transaction
from .terminal import needs_terminal


@dataclasses.dataclass(frozen=True)
class TaskEdit:
    """The changes `tp task edit` asked for. `None` or empty means "leave as is"."""

    title: str | None = None
    parent: str | None = None
    clear_parent: bool = False
    priority: int | None = None
    verify: str | None = None
    description: str | None = None
    add_deps: tuple[str, ...] = ()
    rm_deps: tuple[str, ...] = ()
    add_accept: tuple[str, ...] = ()
    rm_accept: tuple[str, ...] = ()
    add_files: tuple[str, ...] = ()
    add_refs: tuple[str, ...] = ()
    rm_refs: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    meta: tuple[tuple[str, Any], ...] = ()
    add_allow: tuple[str, ...] = ()
    rm_allow: tuple[str, ...] = ()
    add_waits: tuple[str, ...] = ()
    rm_waits: tuple[str, ...] = ()
    owner: Owner | None = None

    def is_empty(self) -> bool:
        """Return True when no flag asked for a change.

        Returns:
            True when this edit equals an empty `TaskEdit`.
        """
        return self == TaskEdit()


def _append_new(existing: list[str], extra: tuple[str, ...]) -> list[str]:
    """Return `existing` with the items of `extra` not already in it appended, in order."""
    result = list(existing)
    for item in extra:
        if item not in result:
            result.append(item)
    return result


def _scalar_changes(task: Task, edit: TaskEdit) -> dict[str, Any]:
    """Return changes to single-valued fields. An empty `--verify ""` clears the command."""
    changes: dict[str, Any] = {}
    if edit.title is not None:
        changes["title"] = edit.title
    if edit.priority is not None:
        changes["priority"] = edit.priority
    if edit.verify is not None:
        changes["verify"] = edit.verify or None
    if edit.description is not None:
        changes["description"] = edit.description
    if edit.owner is not None:
        changes["owner"] = edit.owner
    if edit.meta:
        changes["meta"] = {**task.meta, **dict(edit.meta)}
    return changes


def _parent_changes(edit: TaskEdit) -> dict[str, Any]:
    """Return the parent change: a new milestone, or none at all with `--no-parent`.

    Raises:
        TpError: `E_USAGE` when both `--parent` and `--no-parent` are given.
    """
    if edit.parent is not None and edit.clear_parent:
        raise TpError(ErrorCode.E_USAGE, "pass --parent ID or --no-parent, not both")
    if edit.clear_parent:
        return {"parent": None}
    if edit.parent is not None:
        return {"parent": edit.parent}
    return {}


def _acceptance_changes(task: Task, edit: TaskEdit) -> dict[str, Any]:
    """Return the acceptance change: `--rm-accept` criteria dropped, then `--add-accept` appended.

    A removal must name a criterion exactly, so a typo refuses rather than removing nothing.

    Raises:
        TpError: `E_USAGE` when an `--rm-accept` names no criterion of the task.
    """
    if not edit.add_accept and not edit.rm_accept:
        return {}
    missing = [text for text in edit.rm_accept if text not in task.acceptance]
    if missing:
        raise TpError(
            ErrorCode.E_USAGE,
            f"{task.id} has no acceptance criterion {missing[0]!r}",
            details={"missing": missing, "acceptance": task.acceptance},
            hint=f"pass it exactly as `tp task show {task.id}` prints it",
        )
    kept = [text for text in task.acceptance if text not in edit.rm_accept]
    return {"acceptance": _append_new(kept, edit.add_accept)}


def _list_changes(task: Task, edit: TaskEdit) -> dict[str, Any]:
    """Return changes to list fields: dependencies, waits, acceptance, files, refs and tags."""
    changes: dict[str, Any] = _acceptance_changes(task, edit)
    if edit.add_deps or edit.rm_deps:
        kept = [dep for dep in task.depends_on if dep not in edit.rm_deps]
        changes["depends_on"] = _append_new(kept, edit.add_deps)
    if edit.add_waits or edit.rm_waits:
        kept = [entry for entry in task.waits_on if entry not in edit.rm_waits]
        changes["waits_on"] = _append_new(kept, edit.add_waits)
    if edit.add_files:
        changes["files"] = _append_new(task.files, edit.add_files)
    if edit.add_refs or edit.rm_refs:
        changes["refs"] = [*without(task.refs, edit.rm_refs), *edit.add_refs]
    if edit.tags:
        changes["tags"] = _append_new(task.tags, edit.tags)
    if edit.add_allow or edit.rm_allow:
        removed = {normalize_glob(glob) for glob in edit.rm_allow}
        kept = [glob for glob in task.allow_paths if glob not in removed]
        changes["allow_paths"] = _append_new(kept, edit.add_allow)
    return changes


def _check_person(tx: Transaction, task: Task, edit: TaskEdit, *, at_terminal: bool) -> None:
    """Raise when a person-only change is asked for without a person at a terminal.

    The person-only changes: `--rm-dep` of an open checkpoint, and `--allow-path`.

    Raises:
        TpError: `E_NEEDS_TERMINAL` when such a change is asked for away from a terminal.
    """  # noqa: DOC501, DOC502 - ruff reads `needs_terminal(...)` as a class; it raises TpError
    if at_terminal:
        return
    if edit.add_allow:
        action = "allowing a protected path for"
        raise needs_terminal(action, task.id)
    for dep_id in edit.rm_deps:
        dep = tx.tasks.get(dep_id)
        if dep is not None and dep.kind is Kind.checkpoint and dep.status not in CLOSED:
            action = f"removing open checkpoint {dep_id} from"
            raise needs_terminal(action, task.id)


def _refuse_moving_parked(task: Task) -> None:
    """Raise when the parent of a parked task is changed; `tp plan unpark --parent` does that.

    Raises:
        TpError: `E_VALIDATION` when `task` is parked.
    """
    if not is_parked(task):
        return
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"{task.id} is parked; it stays under the Parked milestone until it is unparked",
        details={"id": task.id, "parent": task.parent},
        hint=f"tp plan unpark {task.id} --parent M-ID",
    )


def apply_edit(
    tx: Transaction,
    task_id: str,
    edit: TaskEdit,
    now: Callable[[], datetime] = utc_now,
    *,
    at_terminal: bool = True,
) -> Task:
    """Apply `edit` to a task and record it; raise if nothing was asked or the result is invalid.

    Args:
        tx: The open transaction holding the tasks.
        task_id: The id of the task to edit.
        edit: The changes asked for.
        now: The clock that stamps `updated_at`.
        at_terminal: Whether a person is at a terminal, for the person-only changes.

    Returns:
        The edited task, as recorded.

    Raises:
        TpError: `E_USAGE` when `edit` is empty, `E_VALIDATION` when the result is invalid.
    """
    if edit.is_empty():
        raise TpError(
            ErrorCode.E_USAGE, "nothing to edit", hint="pass at least one field flag, e.g. --title"
        )
    task = tx.get(task_id)
    check_owner(task.kind, edit.owner)
    _check_person(tx, task, edit, at_terminal=at_terminal)
    for dep in edit.add_deps:
        tx.get(dep)
    changes = _scalar_changes(task, edit) | _parent_changes(edit) | _list_changes(task, edit)
    changes["updated_at"] = now()
    try:
        updated = task.updated(changes)
    except ValidationError as exc:
        raise TpError(ErrorCode.E_VALIDATION, f"invalid edit to {task.id}: {exc}") from exc
    if "parent" in changes:
        _refuse_moving_parked(task)
        check_parent(updated, tx)
    refuse_parked_dependencies(updated, edit.add_deps, tx.tasks)
    candidate = {**tx.tasks, updated.id: updated}
    ensure_acyclic(candidate)
    tx.replace(updated, "edit")
    return updated
