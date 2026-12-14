"""`tp doc`: create, list, show, link and change the status of plan and spec documents."""

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.text import Text

from ..docs import DocFile, DocStore, split_frontmatter
from ..errors import ErrorCode, TpError
from ..models import DocKind, DocStatus
from ..options import Runtime, expand_ids, runtime
from ..render.table import doc_table
from .args import DocIdArg

doc_app = typer.Typer(no_args_is_help=True, help="Plans, specs, ADRs and notes in .plan/docs/.")

TitleArg = Annotated[str, typer.Argument(help="Document title.", show_default=False)]
KindOption = Annotated[DocKind, typer.Option("--kind", help="spec, plan, adr or note.")]
FromFileOption = Annotated[
    Path | None, typer.Option("--from-file", help="Use this markdown file as the body.")
]
KindFilterOption = Annotated[DocKind | None, typer.Option("--kind", help="Only this kind.")]
StatusFilterOption = Annotated[DocStatus | None, typer.Option("--status", help="Only this status.")]
TaskIdsArg = Annotated[
    list[str], typer.Argument(help="Task ids to link.", show_default=False, callback=expand_ids)
]
StatusArg = Annotated[
    DocStatus, typer.Argument(help="draft, approved or superseded.", show_default=False)
]


def doc_data(doc_file: DocFile, root: Path, *, body: bool = False) -> dict[str, Any]:
    """Return a doc as its JSON output object: frontmatter, path, and optionally the body.

    Args:
        doc_file: The doc and its file.
        root: The repo root, which `path` is relative to.
        body: Whether to include the body text.

    Returns:
        The doc's frontmatter fields, its `path`, and `body` when asked for.
    """
    data = doc_file.doc.model_dump(mode="json")
    data["path"] = doc_file.path.relative_to(root).as_posix()
    if body:
        data["body"] = doc_file.body
    return data


def _docs(rt: Runtime) -> tuple[DocStore, Path]:
    """Return the doc store and the repo root."""
    store = rt.store()
    return DocStore(store.paths.docs, rt.settings.doc_prefix), store.paths.root


def _read_body(path: Path | None) -> str:
    """Return the body for a new doc: the file's text without any frontmatter, or a stub.

    Args:
        path: The `--from-file` file, or `None`.

    Returns:
        The file's text without frontmatter, or an empty string when there is no file.

    Raises:
        TpError: `E_USAGE` when the file cannot be read or its frontmatter is invalid.
    """
    if path is None:
        return ""
    try:
        _, body = split_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise TpError(ErrorCode.E_USAGE, f"cannot read --from-file {path}: {exc}") from exc
    return body


@doc_app.command("new")
def doc_new_command(
    ctx: typer.Context,
    title: TitleArg,
    *,
    kind: KindOption = DocKind.note,
    from_file: FromFileOption = None,
) -> None:
    """Create a doc; prints its id and path."""
    body = _read_body(from_file)
    rt = runtime(ctx)
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix, store.ids)
    with store.transaction(rt.settings.actor) as tx:
        doc_file = docs.create(title, kind, body or f"# {title}\n")
        tx.record("doc.new", doc_file.doc.id, None, doc_file.doc.model_dump(mode="json"))
    data = doc_data(doc_file, store.paths.root)
    line = f"{doc_file.doc.id} {data['path']}"
    rt.emitter.ok(data, Text(line), brief=line)


@doc_app.command("list")
def doc_list_command(
    ctx: typer.Context, *, kind: KindFilterOption = None, status: StatusFilterOption = None
) -> None:
    """List docs."""
    rt = runtime(ctx)
    docs, root = _docs(rt)
    matched = [
        doc_file
        for doc_file in docs.all()
        if (kind is None or doc_file.doc.kind is kind)
        and (status is None or doc_file.doc.status is status)
    ]
    ids = "\n".join(doc_file.doc.id for doc_file in matched)
    rt.emitter.ok([doc_data(doc_file, root) for doc_file in matched], doc_table(matched), brief=ids)


@doc_app.command("show")
def doc_show_command(ctx: typer.Context, doc_id: DocIdArg) -> None:
    """Print a doc: frontmatter and body."""
    rt = runtime(ctx)
    docs, root = _docs(rt)
    doc_file = docs.get(doc_id)
    rt.emitter.text(doc_data(doc_file, root, body=True), doc_file.path.read_text(encoding="utf-8"))


@doc_app.command("link")
def doc_link_command(ctx: typer.Context, doc_id: DocIdArg, task_ids: TaskIdsArg) -> None:
    """Link a doc and tasks both ways."""
    rt = runtime(ctx)
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    with store.transaction(rt.settings.actor) as tx:
        docs.get(doc_id)
        tasks = [tx.get(task_id) for task_id in task_ids]
        doc_file = docs.link(doc_id, task_ids, tx.now)
        tx.record("doc.link", doc_id, None, {"tasks": list(task_ids)})
        for task in tasks:
            if doc_id not in task.docs:
                tx.replace(
                    task.updated({"docs": [*task.docs, doc_id], "updated_at": tx.now()}), "link"
                )
    data = doc_data(doc_file, store.paths.root)
    rt.emitter.ok(data, Text(f"{doc_id} linked to {', '.join(task_ids)}"), brief=doc_id)


@doc_app.command("status")
def doc_status_command(ctx: typer.Context, doc_id: DocIdArg, status: StatusArg) -> None:
    """Change a doc's status."""
    rt = runtime(ctx)
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    with store.transaction(rt.settings.actor) as tx:
        before = docs.get(doc_id).doc.status
        doc_file = docs.set_status(doc_id, status, tx.now)
        if before is not status:
            tx.record("doc.status", doc_id, {"status": str(before)}, {"status": str(status)})
    rt.emitter.ok(doc_data(doc_file, store.paths.root), Text(f"{doc_id} {status}"), brief=doc_id)
