"""Typer parameter types shared by several commands, and small helpers for their output.

A task is printed one of three ways: whole (`task_data`, what `--full` asks for), lean
(`lean_task_data`, the default of the commands that print a task), or, by a command that changed
it, as an acknowledgement (`task_ack`). Every write command chooses between that and `--full`
through `task_result`, which drops an empty extra by the rule `lean_fields` trims any task-like
object with.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.text import Text

from ..blind import LinkedDoc
from ..docs import DocStore
from ..models import Owner, Task
from ..options import qualify_subject

# The fields a lean task object keeps whatever they hold.
ALWAYS_KEPT = frozenset({"id", "title", "kind", "status"})

TaskIdArg = Annotated[
    str,
    typer.Argument(
        help="Task id, e.g. T-0001 or T-1, or api:T-0001 for project api.",
        show_default=False,
        callback=qualify_subject,
    ),
]
DocIdArg = Annotated[
    str,
    typer.Argument(
        help="Doc id, e.g. D-0001 or D-1, or api:D-0001 for project api.",
        show_default=False,
        callback=qualify_subject,
    ),
]
ReasonOption = Annotated[
    str | None, typer.Option("--reason", help="Why; recorded in the task's notes.")
]
OwnerOption = Annotated[
    Owner | None, typer.Option("--owner", help="Who does the task: agent or human.")
]
OutputPathOption = Annotated[
    Path | None,
    typer.Option(
        "--output", "-o", help="Write to this file instead of stdout.", show_default=False
    ),
]


def task_data(task: Task) -> dict[str, Any]:
    """Return a task as its JSON output object.

    Args:
        task: The task to report.

    Returns:
        The task's JSON-ready fields.
    """
    return task.model_dump(mode="json")


def _is_empty(value: object) -> bool:
    """Return True for null, or an empty string, list or mapping; never for `False` or `0`."""
    if value is None:
        return True
    if isinstance(value, str | list | tuple | dict):
        return len(value) == 0
    return False


def lean_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of a task-like object without its null and empty fields.

    A field is dropped when it is null, an empty string, an empty list or an empty mapping. `id`,
    `title`, `kind` and `status` are always kept; `False` and `0` are values, so kept too. Only
    the top level is trimmed: a field's own contents are left as they are.

    Args:
        data: A task's JSON object, or a row describing a task, such as a tree row.

    Returns:
        A new dict holding the fields that carry a value, in their order.
    """
    lean: dict[str, Any] = {}
    for name, value in data.items():
        if name in ALWAYS_KEPT or not _is_empty(value):
            lean[name] = value
    return lean


def lean_task_data(task: Task) -> dict[str, Any]:
    """Return a task as its lean JSON object: `task_data` without null or empty fields.

    Args:
        task: The task to report.

    Returns:
        The task's JSON-ready fields that hold a value, and always `id`, `title`, `kind`, `status`.
    """
    return lean_fields(task_data(task))


def task_ack(task: Task, **extras: object) -> dict[str, Any]:
    """Return the acknowledgement a write command prints in place of the task.

    Args:
        task: The task the command changed.
        **extras: What the command itself produced, such as `plan_commit` or `warnings`.

    Returns:
        The task's `id`, `status` and `title`, then each of `extras`.
    """
    ack: dict[str, Any] = {"id": task.id, "status": str(task.status), "title": task.title}
    ack.update(extras)
    return ack


def task_result(
    task: Task, whole: Mapping[str, Any], *, full: bool, **extras: object
) -> dict[str, Any]:
    """Return what a command that changed a task writes in JSON: the task's ack, or `whole`.

    The one place a write command chooses between the acknowledgement and what it wrote before.
    A command whose 0.9.0 output was the task plus what it produced passes
    `task_data(task) | produced` as `whole` and `**produced` as the extras; an extra the whole
    output already holds, such as `tp task done`'s `branch`, is passed as an extra alone.

    Args:
        task: The task the command changed.
        whole: What the command wrote before acknowledgements, written as it is under `--full`.
        full: The `--full` switch, `rt.settings.full`.
        **extras: What the command itself produced; each null or empty one is left out, as a lean
            task object leaves out its empty fields, but `False` and `0` are kept.

    Returns:
        A copy of `whole` under `--full`, else the task's `id`, `status` and `title` and each
        extra that holds a value.
    """
    if full:
        return dict(whole)
    produced: dict[str, object] = {}
    for name, value in extras.items():
        if not _is_empty(value):
            produced[name] = value
    return task_ack(task, **produced)


def linked_docs(docs: DocStore, root: Path) -> dict[str, LinkedDoc]:
    """Return every doc of the store as a `LinkedDoc`, keyed by id, its path repo-relative.

    Args:
        docs: The store's docs.
        root: The repo root the paths are made relative to.

    Returns:
        Each doc's id, title and `/`-separated path, by doc id.
    """
    found: dict[str, LinkedDoc] = {}
    for doc_file in docs.all():
        path = doc_file.path.relative_to(root).as_posix()
        found[doc_file.doc.id] = LinkedDoc(id=doc_file.doc.id, title=doc_file.doc.title, path=path)
    return found


def moved(task: Task, verb: str | None = None) -> Text:
    """Return a one-line confirmation such as `T-0001 -> doing`.

    Args:
        task: The task that changed.
        verb: What happened; defaults to the task's status.

    Returns:
        The id in bold, the verb and the title.
    """
    action = verb or str(task.status)
    return Text.assemble((task.id, "bold"), f" {action}: {task.title}")
