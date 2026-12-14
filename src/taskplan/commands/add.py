"""`tp task add`: create one task from flags, or many from a YAML/JSON file."""

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..creating import NewTask, add_task, add_tasks, check_allowances, read_task_file
from ..docs import DocStore
from ..errors import ErrorCode, TpError
from ..inbox import ensure_parked, resolve_inbox
from ..meta_pairs import parse_meta
from ..models import Kind, Task
from ..options import Runtime, expand_id, expand_ids, runtime
from ..parents import refuse_new_orphans
from ..person_steps import missing_steps
from ..sensitive import missing_checkpoints
from ..store import Store, Transaction
from ..terminal import at_terminal
from ..waits import WaitReader, check_new_waits
from .args import OwnerOption, task_data, task_result
from .warning_report import report_warnings

TitleArg = Annotated[str | None, typer.Argument(help="One-line title.", show_default=False)]
KindOption = Annotated[
    Kind, typer.Option("--kind", help="milestone, task, bug, chore or checkpoint.")
]
ParentOption = Annotated[
    str | None,
    typer.Option("--parent", help="Milestone id this task belongs to.", callback=expand_id),
]
WaitOption = Annotated[
    list[str] | None,
    typer.Option(
        "--wait",
        help="Task in another registered project that must be done on its main_ref, "
        "e.g. api:T-0012; repeatable.",
        callback=expand_ids,
    ),
]
DepOption = Annotated[
    list[str] | None,
    typer.Option("--dep", help="Task id that must be done first; repeatable.", callback=expand_ids),
]
PriorityOption = Annotated[int, typer.Option("--priority", min=0, max=3, help="0 (highest) to 3.")]
VerifyOption = Annotated[
    str | None, typer.Option("--verify", help="Shell command; exit 0 means done.")
]
AcceptOption = Annotated[
    list[str] | None, typer.Option("--accept", help="Acceptance criterion; repeatable.")
]
DocOption = Annotated[
    list[str] | None, typer.Option("--doc", help="Doc id to link; repeatable.", callback=expand_ids)
]
RefOption = Annotated[
    list[str] | None,
    typer.Option("--ref", help="Repo file to read, e.g. docs/design.md#caching; repeatable."),
]
TagOption = Annotated[list[str] | None, typer.Option("--tag", help="Tag; repeatable.")]
MetaOption = Annotated[
    list[str] | None, typer.Option("--meta", help="key=value metadata; repeatable.")
]
DescOption = Annotated[str | None, typer.Option("--desc", help="Markdown description.")]
DescFileOption = Annotated[
    Path | None, typer.Option("--desc-file", help="Read the description from a file.")
]
AllowPathOption = Annotated[
    list[str] | None,
    typer.Option(
        "--allow-path", help="Let the task change protected files matching a glob; a person only."
    ),
]
InboxOption = Annotated[
    bool,
    typer.Option(
        "--inbox",
        help="File the task under the project's Inbox milestone, creating it if needed.",
    ),
]
ParkOption = Annotated[
    bool,
    typer.Option(
        "--park",
        help="Add it parked: off the critical path, under the Parked milestone; --parent is "
        "where it goes when unparked.",
    ),
]
FromFileOption = Annotated[
    Path | None, typer.Option("--from-file", help="Bulk-create from a YAML or JSON file.")
]


def _description(desc: str | None, desc_file: Path | None) -> str:
    """Return the description from `--desc` or `--desc-file`, refusing both.

    Raises:
        TpError: `E_USAGE` when both are given, or `--desc-file` cannot be read.
    """
    if desc is not None and desc_file is not None:
        raise TpError(ErrorCode.E_USAGE, "pass --desc or --desc-file, not both")
    if desc_file is None:
        return desc or ""
    try:
        return desc_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise TpError(ErrorCode.E_USAGE, f"cannot read --desc-file {desc_file}: {exc}") from exc


def add_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    title: TitleArg = None,
    *,
    kind: KindOption = Kind.task,
    parent: ParentOption = None,
    dep: DepOption = None,
    wait: WaitOption = None,
    priority: PriorityOption = 2,
    verify: VerifyOption = None,
    accept: AcceptOption = None,
    doc: DocOption = None,
    ref: RefOption = None,
    tag: TagOption = None,
    meta: MetaOption = None,
    desc: DescOption = None,
    desc_file: DescFileOption = None,
    from_file: FromFileOption = None,
    inbox: InboxOption = False,
    park: ParkOption = False,
    allow_path: AllowPathOption = None,
    owner: OwnerOption = None,
) -> None:
    """Create a task and print its id, or bulk-create tasks with --from-file."""  # noqa: DOC501 - a command's docstring is its --help
    if from_file is not None:
        _add_from_file(ctx, from_file, has_title=title is not None)
        return
    if title is None:
        raise TpError(
            ErrorCode.E_USAGE,
            "tp task add needs a TITLE or --from-file",
            hint='tp task add "Write the parser"',
        )
    if inbox and parent is not None:
        raise TpError(
            ErrorCode.E_USAGE,
            "pass --parent ID or --inbox, not both",
            hint="--inbox files the task under the Inbox milestone",
        )
    if inbox and park:
        raise TpError(
            ErrorCode.E_USAGE,
            "pass --inbox or --park, not both",
            hint="--park files the task under the Parked milestone; --parent says where it returns",
        )
    new = NewTask(
        title=title,
        kind=kind,
        parent=parent,
        depends_on=dep or [],
        priority=priority,
        description=_description(desc, desc_file),
        acceptance=accept or [],
        verify=verify,
        docs=doc or [],
        refs=ref or [],
        tags=tag or [],
        meta=dict(parse_meta(meta or [])),
        allow_paths=allow_path or [],
        waits_on=wait or [],
        owner=owner,
        inbox=inbox,
        park=park,
    )
    rt = runtime(ctx)
    if new.waits_on:
        check_new_waits(new.waits_on, rt.wait_context(), WaitReader())
    check_allowances([new], at_terminal=at_terminal(required=rt.settings.approve_requires_tty))
    store = rt.store()
    prefixes = rt.prefixes()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    known = {task.id: task for task in store.load_tasks()}
    refuse_new_orphans([new], known, rt.settings.require_parent)
    with store.transaction(rt.settings.actor) as tx:
        (placed,) = resolve_inbox(tx, [new], prefixes.milestone, docs)
        _ensure_parked(tx, [new], prefixes.milestone, docs)
        task = add_task(tx, placed, tx.allocate_id(prefixes.for_kind(kind)), docs)
    data = _created(task, full=rt.settings.full)
    rt.emitter.ok(report_warnings(data, missing_steps([task])), brief=task.id)


def _created(task: Task, *, full: bool) -> dict[str, object]:
    """Return a new task as `tp task add` writes it: its ack and parent, or the whole task."""
    return task_result(task, task_data(task), full=full, parent=task.parent)


def _ensure_parked(tx: Transaction, items: list[NewTask], prefix: str, docs: DocStore) -> None:
    """Create the Parked milestone first when an item asks to be added parked."""
    if any(item.park for item in items):
        ensure_parked(tx, prefix, docs)


def _add_from_file(ctx: typer.Context, path: Path, *, has_title: bool) -> None:
    """Create every task in a bulk file, resolving symbolic keys; print the new ids.

    Raises:
        TpError: `E_USAGE` when a `TITLE` is also given.
    """
    if has_title:
        raise TpError(ErrorCode.E_USAGE, "pass a TITLE or --from-file, not both")
    items = read_task_file(path)
    rt = runtime(ctx)
    entries: list[str] = []
    for item in items:
        entries.extend(item.waits_on)
    if entries:
        check_new_waits(entries, rt.wait_context(), WaitReader())
    check_allowances(items, at_terminal=at_terminal(required=rt.settings.approve_requires_tty))
    store = rt.store()
    prefixes = rt.prefixes()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    known = {task.id: task for task in store.load_tasks()}
    refuse_new_orphans(items, known, rt.settings.require_parent)
    with store.transaction(rt.settings.actor) as tx:
        placed = resolve_inbox(tx, items, prefixes.milestone, docs)
        _ensure_parked(tx, items, prefixes.milestone, docs)
        created = add_tasks(tx, placed, prefixes, docs)
    _report_created(rt, store, items, created)


def _report_created(rt: Runtime, store: Store, items: list[NewTask], created: list[Task]) -> None:
    """Print the new tasks' acks (whole tasks with --full) and keys, with any warnings."""
    ids = [task.id for task in created]
    keys = {item.key: task.id for item, task in zip(items, created, strict=True) if item.key}
    entries = [_created(task, full=rt.settings.full) for task in created]
    data: dict[str, object] = {"created": entries, "keys": keys}
    tasks = {task.id: task for task in store.load_tasks()}
    warnings = [
        *missing_checkpoints(tasks, rt.settings.checkpoint_after_tags),
        *missing_steps(created),
    ]
    data = report_warnings(data, warnings)
    rt.emitter.ok(data, human=Text("\n".join(ids)), brief="\n".join(ids))
