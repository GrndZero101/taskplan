"""`tp store import markdown`: one-way bootstrap from an existing checklist plan."""

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..docs import DocStore
from ..errors import ErrorCode, TpError
from ..importer import PlanSection, import_plan, parse_plan
from ..inbox import ensure_inbox
from ..models import Task
from ..options import runtime
from ..store import Transaction
from .args import task_data

import_app = typer.Typer(
    no_args_is_help=True, help="Bootstrap the store from existing files (one-way)."
)

PlanFileArg = Annotated[
    Path, typer.Argument(help="Markdown file with ## headings and - [ ] items.", show_default=False)
]


def _park_loose_items(
    tx: Transaction, sections: list[PlanSection], prefix: str, docs: DocStore
) -> list[Task]:
    """Point the untitled section's items at the Inbox.

    Returns:
        The Inbox when this created it, else nothing.
    """
    loose = [section for section in sections if section.title is None and section.items]
    if not loose:
        return []
    known = set(tx.tasks)
    inbox = ensure_inbox(tx, prefix, docs)
    for section in loose:
        section.parent = inbox.id
    return [] if inbox.id in known else [inbox]


@import_app.command("markdown")
def import_markdown_command(ctx: typer.Context, path: PlanFileArg) -> None:
    """Create milestones from ## headings and tasks from - [ ] items beneath them."""  # noqa: DOC501 - a command's docstring is its --help
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TpError(
            ErrorCode.E_USAGE, f"cannot read {path}: {exc}", hint="pass a markdown file"
        ) from exc
    sections = parse_plan(text)
    if not any(section.items for section in sections):
        raise TpError(ErrorCode.E_VALIDATION, f"no `- [ ]` checklist items found in {path}")
    rt = runtime(ctx)
    store = rt.store()
    prefixes = rt.prefixes()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    with store.transaction(rt.settings.actor) as tx:
        created: list[Task] = []
        if rt.settings.require_parent != "off":
            created.extend(_park_loose_items(tx, sections, prefixes.milestone, docs))
        created.extend(import_plan(tx, sections, prefixes, docs))
    ids = "\n".join(task.id for task in created)
    rt.emitter.ok(
        [task_data(task) for task in created],
        Text(f"imported {len(created)} tasks\n{ids}"),
        brief=ids,
    )
