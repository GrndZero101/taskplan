"""`tp task brief ID`: the task and the doc sections its refs name, in one output (read-only).

`--blind` presents the task as `tp task show --blind` does, for a verifier; the brief then carries no
notes, files, verify result, commit, approval or sign-offs. `--max-chars` (default from the
setting `brief_max_chars`) caps the included sections and doc bodies; `--with-parent` adds the
milestone's refs. A ref that cannot be followed is shown as an error line, and the command still
exits 0.
"""

import dataclasses
from typing import Annotated

import typer

from ..blind import blind_markdown, blind_view
from ..brief import BriefOptions, BriefSources, build_brief
from ..docs import DocStore
from ..errors import task_not_found
from ..models import Task
from ..options import Runtime, runtime
from ..render.briefmd import brief_markdown
from ..render.markdown import ExportOptions, task_markdown
from .args import TaskIdArg, lean_task_data, linked_docs, task_data

BlindOption = Annotated[
    bool,
    typer.Option("--blind", help="The task as `tp task show --blind` gives it, for a verifier."),
]
MaxCharsOption = Annotated[
    int | None,
    typer.Option("--max-chars", min=1, help="Cap on the included text (default: brief_max_chars)."),
]
WithParentOption = Annotated[
    bool, typer.Option("--with-parent", help="Also read the parent milestone's refs.")
]


def _presented(
    task: Task, sources: BriefSources, doc_store: DocStore, *, blind: bool, full: bool
) -> tuple[object, str]:
    """Return the task as the brief shows it, as JSON and as markdown: lean, full, or blind."""
    if blind:
        view = blind_view(task, linked_docs(doc_store, sources.root))
        return view, blind_markdown(view)
    titles = {doc_id: doc_file.doc.title for doc_id, doc_file in sources.docs.items()}
    index = sources.index
    merged = {task.id: tuple(index.merged_in(task))} if index is not None else {}
    export = ExportOptions(project=sources.root.name, merged_in=merged)
    shown = task_data(task) if full else lean_task_data(task)
    return shown, task_markdown(task, sources.tasks, export, titles)


@dataclasses.dataclass(frozen=True)
class BriefRequest:
    """How `tp task brief` was asked to present a task: blind, its cap, and the parent's refs."""

    blind: bool = False
    max_chars: int | None = None
    with_parent: bool = False


def brief_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    blind: BlindOption = False,
    max_chars: MaxCharsOption = None,
    with_parent: WithParentOption = False,
) -> None:
    """Print a task with the text of the doc sections its refs name, its docs and dependencies."""
    rt = runtime(ctx)
    wanted = BriefRequest(blind=blind, max_chars=max_chars, with_parent=with_parent)
    emit_brief(rt, task_id, wanted)


def emit_brief(rt: Runtime, task_id: str, wanted: BriefRequest | None = None) -> None:
    """Write the brief of `task_id`, as `tp task brief` does; `tp task next --start --brief` too.

    Args:
        rt: The command's runtime.
        task_id: The task to brief.
        wanted: The options `tp task brief` was given; its defaults when None.

    Raises:
        TpError: `E_NOT_FOUND` when `task_id` names no task.
    """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it raises TpError
    request = wanted or BriefRequest()
    store = rt.store()
    tasks = {task.id: task for task in store.load_tasks()}
    task = tasks.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    doc_store = DocStore(store.paths.docs, rt.settings.doc_prefix)
    doc_files = {doc_file.doc.id: doc_file for doc_file in doc_store.all()}
    sources = BriefSources(
        root=store.paths.root, tasks=tasks, docs=doc_files, index=rt.commit_index()
    )
    shown, task_text = _presented(
        task, sources, doc_store, blind=request.blind, full=rt.settings.full
    )
    options = BriefOptions(
        max_chars=request.max_chars or rt.settings.brief_max_chars, with_parent=request.with_parent
    )
    brief = build_brief(task, shown, sources, options)
    rt.emitter.text(brief, brief_markdown(brief, task_text))
