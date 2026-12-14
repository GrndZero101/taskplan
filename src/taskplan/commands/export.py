"""`tp store export`: render the store to markdown, for people, PRs and re-priming a fresh session.

Export never changes the store. Every target writes to stdout unless `-o PATH` is given, and
shares the filter options; `export all` writes a directory instead.
"""

import dataclasses
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..blind import blind_markdown, blind_view
from ..docs import DocStore
from ..errors import ErrorCode, TpError, task_not_found
from ..exporting import export_all, render_template, template_context
from ..models import Status, Task, utc_now
from ..options import Runtime, runtime
from ..render.markdown import (
    ExportOptions,
    NotesMode,
    board_markdown,
    doc_markdown,
    plan_markdown,
    task_markdown,
)
from ..render.runmd import run_markdown
from ..waits import WaitReader, describe_waiting, unsatisfied
from .args import DocIdArg, OutputPathOption, TaskIdArg, linked_docs
from .runs import RunIdArg, build_report

export_app = typer.Typer(no_args_is_help=True, help="Render the store to markdown (read-only).")

StatusOption = Annotated[
    list[Status] | None, typer.Option("--status", help="Only tasks with this status; repeatable.")
]
NotesOption = Annotated[
    bool | None,
    typer.Option(
        "--include-notes/--no-notes",
        help="All notes, or none. Default: the last 3 per task.",
        show_default=False,
    ),
]
MetaOption = Annotated[bool, typer.Option("--include-meta", help="Render each task's meta.")]
TemplateOption = Annotated[
    Path | None, typer.Option("--template", help="Jinja2 template to render instead.")
]
BlindOption = Annotated[
    bool, typer.Option("--blind", help="Only what the task asks for, as `tp task show --blind`.")
]
NoTimestampOption = Annotated[
    bool, typer.Option("--no-timestamp", help="Omit the export time from the header.")
]
WithTasksOption = Annotated[
    bool, typer.Option("--with-tasks", help="Append the linked tasks' live status.")
]
DirOption = Annotated[
    Path, typer.Option("--dir", help="Directory to write into.", show_default=False)
]


def _notes_mode(*, notes: bool | None) -> NotesMode:
    """Return the notes mode for `--include-notes` / `--no-notes` / neither."""
    if notes is None:
        return NotesMode.last
    return NotesMode.all if notes else NotesMode.none


def _options(
    rt: Runtime,
    statuses: list[Status] | None,
    *,
    notes: bool | None,
    meta: bool,
    no_timestamp: bool,
) -> ExportOptions:
    """Return the shared export options built from the flags."""
    held = unsatisfied(rt.store().load_tasks(), WaitReader())
    return ExportOptions(
        project=rt.root().name,
        statuses=tuple(statuses or ()),
        notes=_notes_mode(notes=notes),
        include_meta=meta,
        exported_at=None if no_timestamp else utc_now(),
        waiting=describe_waiting(held),
    )


def _with_merged_in(rt: Runtime, options: ExportOptions, tasks: dict[str, Task]) -> ExportOptions:
    """Return `options` carrying where each task landed on `main_ref`, when in a git repository."""
    index = rt.commit_index()
    if index is None:
        return options
    merged = {task_id: tuple(index.merged_in(task)) for task_id, task in tasks.items()}
    return dataclasses.replace(options, merged_in=merged)


def _tasks(rt: Runtime) -> dict[str, Task]:
    """Return every task, indexed by id."""
    return {task.id: task for task in rt.store().load_tasks()}


def _docs(rt: Runtime) -> DocStore:
    """Return the store's docs."""
    return DocStore(rt.store().paths.docs, rt.settings.doc_prefix)


def _emit(rt: Runtime, text: str, output: Path | None, target: str) -> None:
    """Write `text` to `output`, or to stdout; in JSON mode report the markdown or the path."""
    if output is None:
        rt.emitter.text({"target": target, "markdown": text}, text)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    rt.emitter.ok(
        {"target": target, "path": str(output)}, Text(f"wrote {output}"), brief=str(output)
    )


def _maybe_template(rt: Runtime, template: Path | None, options: ExportOptions) -> str | None:
    """Return `template` rendered when given, else None."""
    if template is None:
        return None
    context = template_context(_tasks(rt), _docs(rt).all(), options)
    return render_template(template, context)


@export_app.command("board")
def export_board_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    output: OutputPathOption = None,
    status: StatusOption = None,
    notes: NotesOption = None,
    include_meta: MetaOption = False,
    template: TemplateOption = None,
    no_timestamp: NoTimestampOption = False,
) -> None:
    """Render the board: progress summary, then tasks grouped by milestone as checklists."""
    rt = runtime(ctx)
    options = _options(rt, status, notes=notes, meta=include_meta, no_timestamp=no_timestamp)
    text = _maybe_template(rt, template, options) or board_markdown(_tasks(rt), options)
    _emit(rt, text, output, "board")


@export_app.command("task")
def export_task_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    output: OutputPathOption = None,
    notes: NotesOption = None,
    include_meta: MetaOption = False,
    no_timestamp: NoTimestampOption = False,
    blind: BlindOption = False,
) -> None:
    """Render one task in full: fields, acceptance, verify, notes and linked docs."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    options = _options(rt, None, notes=notes, meta=include_meta, no_timestamp=no_timestamp)
    tasks = _tasks(rt)
    task = tasks.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    if blind:
        view = blind_view(task, linked_docs(_docs(rt), rt.root()))
        _emit(rt, blind_markdown(view), output, f"task:{task_id}")
        return
    options = _with_merged_in(rt, options, {task_id: task})
    titles = {doc_file.doc.id: doc_file.doc.title for doc_file in _docs(rt).all()}
    _emit(rt, task_markdown(task, tasks, options, titles), output, f"task:{task_id}")


@export_app.command("doc")
def export_doc_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    doc_id: DocIdArg,
    *,
    output: OutputPathOption = None,
    with_tasks: WithTasksOption = False,
    status: StatusOption = None,
    no_timestamp: NoTimestampOption = False,
) -> None:
    """Render a plan or spec doc, optionally with its linked tasks' live status."""
    rt = runtime(ctx)
    options = _options(rt, status, notes=None, meta=False, no_timestamp=no_timestamp)
    doc_file = _docs(rt).get(doc_id)
    _emit(
        rt,
        doc_markdown(doc_file, _tasks(rt), options, with_tasks=with_tasks),
        output,
        f"doc:{doc_id}",
    )


@export_app.command("plan")
def export_plan_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    output: OutputPathOption = None,
    status: StatusOption = None,
    notes: NotesOption = None,
    include_meta: MetaOption = False,
    template: TemplateOption = None,
    no_timestamp: NoTimestampOption = False,
) -> None:
    """Render the combined plan: approved docs, the board and open blockers, in one file."""
    rt = runtime(ctx)
    options = _options(rt, status, notes=notes, meta=include_meta, no_timestamp=no_timestamp)
    text = _maybe_template(rt, template, options) or plan_markdown(
        _docs(rt).all(), _tasks(rt), options
    )
    _emit(rt, text, output, "plan")


@export_app.command("run")
def export_run_command(
    ctx: typer.Context, run_id: RunIdArg, *, output: OutputPathOption = None
) -> None:
    """Render a run's report as a markdown review page; the same store gives the same page."""
    rt = runtime(ctx)
    report = build_report(rt, run_id)
    _emit(rt, run_markdown(report), output, f"run:{run_id}")


@export_app.command("all")
def export_all_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    directory: DirOption,
    status: StatusOption = None,
    notes: NotesOption = None,
    include_meta: MetaOption = False,
    no_timestamp: NoTimestampOption = False,
) -> None:
    """Write the board, every task and every doc as files, plus an index.md linking them."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    if directory.exists() and not directory.is_dir():
        raise TpError(ErrorCode.E_USAGE, f"--dir {directory} is a file", hint="pass a directory")
    options = _options(rt, status, notes=notes, meta=include_meta, no_timestamp=no_timestamp)
    tasks = _tasks(rt)
    written = export_all(directory, tasks, _docs(rt).all(), _with_merged_in(rt, options, tasks))
    data = {"dir": str(directory), "files": [vars(item) for item in written]}
    rt.emitter.ok(data, Text(f"wrote {len(written)} files to {directory}"), brief=str(directory))
