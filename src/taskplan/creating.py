"""Creating tasks, one at a time (`tp task add TITLE`) or in bulk from a file (`tp task add --from-file`).

Flow of a bulk add: `read_task_file` parses YAML or JSON into `NewTask`s; `add_tasks` checks the
items (`_check_items`), reserves an id for each in file order in one block
(`Transaction.allocate_ids`, under one lock of the clone's id mark), maps each `key` to its id,
and rewrites symbolic `parent` /
`depends_on` references to ids (`_resolve_refs`). It then builds every task (`_build`) and adds
them all before checking any references (`_check_refs`), so an item may refer to one later in the
file. Finally the whole dependency graph is checked for cycles. Everything happens inside one
transaction, so a bad item adds nothing.

An item asked for `park` is built parked under the Parked milestone (`_build`), which the command
creates first (`inbox.ensure_parked`); its own `parent` is kept as where it came from. A task that
is not parked may not depend on one that is (`parked.refuse_parked_dependencies`).
"""

import dataclasses
import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from .docs import DocStore
from .errors import ErrorCode, TpError
from .graph import ensure_acyclic
from .meta_pairs import meta_mapping
from .models import CLOSED, Kind, Owner, Parked, Status, Task, utc_now
from .parked import find_parked, refuse_parked_dependencies, refuse_parked_parent
from .store import Transaction
from .terminal import needs_terminal


@dataclasses.dataclass(frozen=True)
class Prefixes:
    """The id prefixes for tasks, milestones and checkpoints."""

    task: str = "T"
    milestone: str = "M"
    checkpoint: str = "C"

    def for_kind(self, kind: Kind) -> str:
        """Return the id prefix for a task of `kind`.

        Args:
            kind: The kind of task to name.

        Returns:
            The milestone, checkpoint or task prefix.
        """
        if kind is Kind.milestone:
            return self.milestone
        if kind is Kind.checkpoint:
            return self.checkpoint
        return self.task


class NewTask(BaseModel):
    """A task to create: the flags of `tp task add`, or one item of a bulk file."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    key: str | None = None
    kind: Kind = Kind.task
    parent: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    priority: int = Field(default=2, ge=0, le=3)
    description: str = ""
    acceptance: list[str] = Field(default_factory=list)
    verify: str | None = None
    docs: list[str] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)
    allow_paths: list[str] = Field(default_factory=list)
    waits_on: list[str] = Field(default_factory=list)
    owner: Owner | None = None
    # Ask for the Inbox as parent; resolved by the command, never stored on the task.
    inbox: bool = False
    # Create it parked, under the Parked milestone; `parent` is remembered as where it came from.
    park: bool = False

    @field_validator("meta", mode="before")
    @classmethod
    def _meta_from_pairs(cls, value: object) -> object:
        """Return `meta` as a mapping, accepting `key=value` strings too, the shape `--meta` takes."""
        return meta_mapping(value)

    @model_validator(mode="after")
    def _inbox_excludes_parent(self) -> NewTask:
        """Return self, refusing an item that names both a parent and the Inbox.

        Returns:
            This item.

        Raises:
            ValueError: When both `parent` and `inbox` are set, or both `inbox` and `park`.
        """
        if self.inbox and self.parent is not None:
            msg = "pass parent or inbox, not both"
            raise ValueError(msg)
        if self.inbox and self.park:
            msg = "pass inbox or park, not both; a parked task lives under the Parked milestone"
            raise ValueError(msg)
        return self


def check_owner(kind: Kind, owner: Owner | None) -> None:
    """Raise `E_USAGE` for an owner given to a checkpoint, which is always the owner's.

    Args:
        kind: The kind of the new task.
        owner: The owner the caller asked for, if any.

    Raises:
        TpError: `E_USAGE` when `owner` is given for a checkpoint.
    """
    if kind is Kind.checkpoint and owner is not None:
        raise TpError(
            ErrorCode.E_USAGE,
            "a checkpoint is always the owner's; --owner is for other kinds",
            hint="drop --owner (or `owner:`) from the checkpoint",
        )


def check_allowances(items: list[NewTask], *, at_terminal: bool) -> None:
    """Raise when a new task allows protected paths and no person is at a terminal.

    Args:
        items: The tasks about to be created.
        at_terminal: Whether a person is at a terminal.

    Raises:
        TpError: `E_USAGE` when a task allows a protected path and no one is there.
    """  # noqa: DOC501, DOC502 - ruff reads `raise needs_terminal(...)` as a class; it raises TpError
    if at_terminal:
        return
    for item in items:
        if item.allow_paths:
            action = "allowing a protected path for new task"
            raise needs_terminal(action, item.title)


def check_parent(task: Task, tx: Transaction) -> None:
    """Raise unless the parent exists, is a milestone, and the task is not one itself.

    An open task may not join a closed milestone, which `tp store check` would then report.

    Args:
        task: The task being created.
        tx: The open transaction, to look the parent up in.

    Raises:
        TpError: `E_VALIDATION` when the parent is missing from the store, is not a milestone,
            is the Parked milestone while the task is not parked, is closed while the task is open, the task is itself a milestone with a parent, or
            the task depends on its own parent, which could then never close.
    """
    if task.parent is None:
        return
    parent = tx.get(task.parent)
    if parent.kind is not Kind.milestone:
        msg = f"parent {parent.id} is a {parent.kind}; only a milestone can have sub-tasks"
        raise TpError(ErrorCode.E_VALIDATION, msg, details={"parent": parent.id})
    if task.kind is Kind.milestone:
        msg = "a milestone cannot have a parent; nesting is one level only"
        raise TpError(ErrorCode.E_VALIDATION, msg, details={"parent": parent.id})
    refuse_parked_parent(task, parent)
    if parent.id in task.depends_on:
        msg = f"{parent.id} is both the parent and a dependency of {task.id}; it could never close"
        hint = f"drop the dependency on {parent.id}, or pick another parent"
        raise TpError(ErrorCode.E_VALIDATION, msg, details={"parent": parent.id}, hint=hint)
    if parent.status in CLOSED and task.status not in CLOSED:
        msg = f"milestone {parent.id} is {parent.status}; an open task cannot join it"
        hint = (
            f"reopen it first with `tp task reopen {parent.id} --reason TEXT`, or pick another"
            if parent.status is Status.done
            else "a cancelled milestone is final; pick another"
        )
        raise TpError(
            ErrorCode.E_VALIDATION,
            msg,
            details={"parent": parent.id, "status": str(parent.status)},
            hint=hint,
        )


def _check_refs(task: Task, tx: Transaction, doc_ids: set[str], docs: DocStore) -> None:
    """Raise for a missing or invalid parent, origin of a parked task, dependency or doc."""
    check_parent(task, tx)
    if task.parked is not None and task.parked.from_parent is not None:
        origin = task.updated({"parent": task.parked.from_parent, "parked": None})
        check_parent(origin, tx)
    for dep in task.depends_on:
        tx.get(dep)
    refuse_parked_dependencies(task, task.depends_on, tx.tasks)
    for doc_id in task.docs:
        if doc_id not in doc_ids:
            docs.get(doc_id)


def _build(new: NewTask, task_id: str, stamp: datetime, holding: str | None = None) -> Task:
    """Return the task `new` describes, as `task_id`, without checking its references.

    A task asked for parked goes under `holding`, the Parked milestone, its own parent kept as
    where it came from.

    Raises:
        TpError: `E_VALIDATION` when the fields do not make a valid task, or one asked for parked
            has no Parked milestone to go under.
    """
    fields = new.model_dump(exclude={"key", "inbox", "park"})
    if new.park:
        if holding is None:
            msg = f"task {task_id} is asked for parked, but no Parked milestone was given"
            hint = "call inbox.ensure_parked first and pass its id as holding"
            raise TpError(ErrorCode.E_VALIDATION, msg, hint=hint)
        fields["parked"] = Parked(ts=stamp, from_parent=new.parent)
        fields["parent"] = holding
    try:
        return Task.model_validate({
            **fields,
            "id": task_id,
            "created_at": stamp,
            "updated_at": stamp,
            "status_since": stamp,
        })
    except ValidationError as exc:
        raise TpError(ErrorCode.E_VALIDATION, f"invalid task {task_id}: {exc}") from exc


def _holding_id(tx: Transaction) -> str | None:
    """Return the id of the Parked milestone in use, which `inbox.ensure_parked` makes, or None."""
    found = find_parked(tx.tasks)
    return found.id if found is not None else None


def _link_docs(tx: Transaction, task: Task, docs: DocStore, now: Callable[[], datetime]) -> None:
    """Add `task` to each doc it links, recording each link."""
    for doc_id in task.docs:
        docs.link(doc_id, [task.id], now)
        tx.record("doc.link", doc_id, None, {"tasks": [task.id]})


def add_task(
    tx: Transaction,
    new: NewTask,
    task_id: str,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> Task:
    """Validate `new` against the store, create it as `task_id`, and link its docs both ways.

    Args:
        tx: The open transaction the task is added to.
        new: The task to create.
        task_id: The id to give it.
        docs: The doc store its docs are linked in.
        now: The clock for its timestamps.

    Returns:
        The created task.
    """
    check_owner(new.kind, new.owner)
    task = _build(new, task_id, now(), _holding_id(tx))
    _check_refs(task, tx, docs.ids(), docs)
    tx.add(task)
    _link_docs(tx, task, docs, now)
    return task


def _resolve(ref: str, keys: Mapping[str, str]) -> str:
    """Return the id a reference names: a key of a task in the same file, else the ref itself."""
    return keys.get(ref, ref)


def _resolve_refs(new: NewTask, keys: Mapping[str, str]) -> NewTask:
    """Return `new` with symbolic parent and dependency keys replaced by ids."""
    parent = _resolve(new.parent, keys) if new.parent is not None else None
    depends_on = [_resolve(dep, keys) for dep in new.depends_on]
    return new.model_copy(update={"parent": parent, "depends_on": depends_on})


def _check_items(items: list[NewTask]) -> None:
    """Raise for an item with an owner it cannot have, or a key two items share.

    Raises:
        TpError: `E_USAGE` for a checkpoint given an owner; `E_VALIDATION` for a repeated key.
    """
    seen: set[str] = set()
    for new in items:
        check_owner(new.kind, new.owner)
        if new.key is None:
            continue
        if new.key in seen:
            msg = f"key {new.key!r} is used by more than one task in the file"
            raise TpError(ErrorCode.E_VALIDATION, msg, details={"key": new.key})
        seen.add(new.key)


def add_tasks(
    tx: Transaction,
    items: list[NewTask],
    prefixes: Prefixes,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> list[Task]:
    """Create every item, resolving symbolic references between them; return the new tasks.

    Args:
        tx: The open transaction the tasks are added to.
        items: The tasks to create, in file order.
        prefixes: The id prefixes for each kind.
        docs: The doc store their docs are linked in.
        now: The clock for their timestamps.

    Returns:
        The created tasks, in the order of `items`.

    Raises:
        TpError: `E_VALIDATION` when two items share a key, or a task is invalid.
    """  # noqa: DOC502 - raised by `_check_items` and `_build`, before and after the ids are reserved
    _check_items(items)
    task_ids = tx.allocate_ids([prefixes.for_kind(new.kind) for new in items])
    keys: dict[str, str] = {}
    for task_id, new in zip(task_ids, items, strict=True):
        if new.key is not None:
            keys[new.key] = task_id
    stamp = now()
    holding = _holding_id(tx)
    created = [
        _build(_resolve_refs(new, keys), task_id, stamp, holding)
        for task_id, new in zip(task_ids, items, strict=True)
    ]
    for task in created:
        tx.add(task)
    doc_ids = docs.ids()
    for task in created:
        _check_refs(task, tx, doc_ids, docs)
        _link_docs(tx, task, docs, now)
    ensure_acyclic(tx.tasks)
    return created


def read_task_file(path: Path) -> list[NewTask]:
    """Parse a YAML or JSON bulk file: a list of tasks, or a mapping with a `tasks` list.

    Args:
        path: The bulk file; `.json` is read as JSON, anything else as YAML.

    Returns:
        The tasks the file holds, in order.

    Raises:
        TpError: `E_VALIDATION` when the file cannot be read, holds no list, or an item is invalid.
    """
    try:
        text = path.read_text(encoding="utf-8")
        loaded = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as exc:
        msg = f"cannot read {path}: {exc}"
        raise TpError(ErrorCode.E_VALIDATION, msg, hint="pass a YAML or JSON file") from exc
    items = loaded.get("tasks") if isinstance(loaded, dict) else loaded
    if not isinstance(items, list):
        msg = f"{path} must hold a list of tasks, or a mapping with a `tasks` list"
        raise TpError(ErrorCode.E_VALIDATION, msg)
    return [_parse_item(item, index, path) for index, item in enumerate(items, start=1)]


def _parse_item(item: object, index: int, path: Path) -> NewTask:
    """Return one item of a bulk file, validated; name its position when it is wrong.

    Raises:
        TpError: `E_VALIDATION` when the item is invalid.
    """
    try:
        return NewTask.model_validate(item)
    except ValidationError as exc:
        msg = f"{path}: task #{index} is invalid: {exc}"
        raise TpError(ErrorCode.E_VALIDATION, msg, details={"index": index}) from exc
