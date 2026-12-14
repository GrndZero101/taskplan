"""`tp task edit`: change a task's fields other than its status."""

from pathlib import Path
from typing import Annotated

import typer

from ..editing import TaskEdit, apply_edit
from ..errors import ErrorCode, TpError
from ..meta_pairs import parse_meta
from ..options import expand_id, expand_ids, runtime
from ..parents import refuse_clearing_parent
from ..person_steps import missing_steps
from ..terminal import at_terminal
from ..waits import WaitReader, check_new_waits
from .args import OwnerOption, TaskIdArg, moved, task_data, task_result
from .warning_report import report_warnings

TitleOption = Annotated[str | None, typer.Option("--title", help="New title.")]
ParentOption = Annotated[
    str | None,
    typer.Option("--parent", help="Move the task under this milestone.", callback=expand_id),
]
NoParentOption = Annotated[
    bool, typer.Option("--no-parent", help="Take the task out of its milestone.")
]
PriorityOption = Annotated[
    int | None, typer.Option("--priority", min=0, max=3, help="0 (highest) to 3.")
]
VerifyOption = Annotated[
    str | None, typer.Option("--verify", help='New verify command; "" clears it.')
]
DescOption = Annotated[str | None, typer.Option("--desc", help="New markdown description.")]
DescFileOption = Annotated[
    Path | None, typer.Option("--desc-file", help="Read the description from a file.")
]
AddWaitOption = Annotated[
    list[str] | None,
    typer.Option(
        "--add-wait",
        help="Wait on a task in another project, e.g. api:T-0012.",
        callback=expand_ids,
    ),
]
RmWaitOption = Annotated[
    list[str] | None,
    typer.Option("--rm-wait", help="Stop waiting on a task; repeatable.", callback=expand_ids),
]
AddDepOption = Annotated[
    list[str] | None,
    typer.Option("--add-dep", help="Add a dependency; repeatable.", callback=expand_ids),
]
RmDepOption = Annotated[
    list[str] | None,
    typer.Option("--rm-dep", help="Remove a dependency; repeatable.", callback=expand_ids),
]
AddAcceptOption = Annotated[
    list[str] | None, typer.Option("--add-accept", help="Add an acceptance criterion; repeatable.")
]
RmAcceptOption = Annotated[
    list[str] | None,
    typer.Option(
        "--rm-accept",
        help="Remove an acceptance criterion, given exactly as tp task show prints it; repeatable.",
    ),
]
AddFileOption = Annotated[
    list[str] | None, typer.Option("--add-file", help="Record a path touched; repeatable.")
]
AddRefOption = Annotated[
    list[str] | None,
    typer.Option("--add-ref", help="Add a repo file to read, e.g. docs/a.md#b; repeatable."),
]
RmRefOption = Annotated[
    list[str] | None, typer.Option("--rm-ref", help="Remove a ref; repeatable.")
]
MetaOption = Annotated[
    list[str] | None, typer.Option("--meta", help="Set key=value metadata; repeatable.")
]
TagOption = Annotated[list[str] | None, typer.Option("--tag", help="Add a tag; repeatable.")]
AllowPathOption = Annotated[
    list[str] | None,
    typer.Option(
        "--allow-path", help="Let this task change protected files matching a glob; a person only."
    ),
]
RmAllowPathOption = Annotated[
    list[str] | None, typer.Option("--rm-allow-path", help="Remove an allowed glob; repeatable.")
]


def _read_desc(desc: str | None, desc_file: Path | None) -> str | None:
    """Return the new description from `--desc` or `--desc-file`, or None for no change.

    Raises:
        TpError: `E_USAGE` when both are given, or `--desc-file` cannot be read.
    """
    if desc_file is None:
        return desc
    if desc is not None:
        raise TpError(ErrorCode.E_USAGE, "pass --desc or --desc-file, not both")
    try:
        return desc_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise TpError(ErrorCode.E_USAGE, f"cannot read --desc-file {desc_file}: {exc}") from exc


def edit_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    title: TitleOption = None,
    parent: ParentOption = None,
    no_parent: NoParentOption = False,
    priority: PriorityOption = None,
    verify: VerifyOption = None,
    desc: DescOption = None,
    desc_file: DescFileOption = None,
    add_dep: AddDepOption = None,
    rm_dep: RmDepOption = None,
    add_wait: AddWaitOption = None,
    rm_wait: RmWaitOption = None,
    add_accept: AddAcceptOption = None,
    rm_accept: RmAcceptOption = None,
    add_file: AddFileOption = None,
    add_ref: AddRefOption = None,
    rm_ref: RmRefOption = None,
    meta: MetaOption = None,
    tag: TagOption = None,
    allow_path: AllowPathOption = None,
    rm_allow_path: RmAllowPathOption = None,
    owner: OwnerOption = None,
) -> None:
    """Update a task's fields."""  # noqa: DOC501 - a command's docstring is its --help
    if no_parent and parent is not None:
        raise TpError(ErrorCode.E_USAGE, "pass --parent ID or --no-parent, not both")
    edit = TaskEdit(
        title=title,
        parent=parent,
        clear_parent=no_parent,
        priority=priority,
        verify=verify,
        description=_read_desc(desc, desc_file),
        add_deps=tuple(add_dep or ()),
        rm_deps=tuple(rm_dep or ()),
        add_accept=tuple(add_accept or ()),
        rm_accept=tuple(rm_accept or ()),
        add_files=tuple(add_file or ()),
        add_refs=tuple(add_ref or ()),
        rm_refs=tuple(rm_ref or ()),
        tags=tuple(tag or ()),
        meta=parse_meta(meta or []),
        add_allow=tuple(allow_path or ()),
        rm_allow=tuple(rm_allow_path or ()),
        add_waits=tuple(add_wait or ()),
        rm_waits=tuple(rm_wait or ()),
        owner=owner,
    )
    rt = runtime(ctx)
    if edit.add_waits:
        check_new_waits(edit.add_waits, rt.wait_context(), WaitReader())
    with rt.store().transaction(rt.settings.actor) as tx:
        if no_parent:
            refuse_clearing_parent(tx.get(task_id), tx.tasks, rt.settings.require_parent)
        person = at_terminal(required=rt.settings.approve_requires_tty)
        task = apply_edit(tx, task_id, edit, at_terminal=person)
    result = task_result(task, task_data(task), full=rt.settings.full)
    data = report_warnings(result, missing_steps([task]))
    rt.emitter.ok(data, moved(task, "edited"), brief=task.id)
