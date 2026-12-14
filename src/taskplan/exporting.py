"""Export targets that go beyond one markdown string: `export all` and Jinja2 templates.

`export_all` writes the board, every task and every doc as separate files plus an `index.md`
linking them, using the renderers in `render/markdown.py`. `render_template` renders a
user-supplied Jinja2 template instead, for the optional `taskplan[templates]` extra.
"""

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .docs import DocFile
from .errors import ErrorCode, TpError
from .models import Task, id_sort_key
from .render.markdown import ExportOptions, board_markdown, doc_markdown, task_markdown
from .render.mdtext import join_blocks, one_line


@dataclasses.dataclass(frozen=True)
class ExportedFile:
    """One file `export all` wrote, relative to the export directory."""

    path: str
    kind: str
    id: str | None = None


def _write(directory: Path, relative: str, text: str) -> None:
    """Write `text` to `directory/relative`, creating parent directories."""
    path = directory / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _index(options: ExportOptions, tasks: list[Task], docs: list[DocFile]) -> str:
    """Return `index.md`, linking the board, every task and every doc."""
    blocks = [[f"# Plan index — {options.project}"], ["- [Board](board.md)"]]
    if tasks:
        blocks.append([
            "## Tasks",
            "",
            *(
                f"- [{task.id}](tasks/{task.id}.md) {one_line(task.title)} — {task.status}"
                for task in tasks
            ),
        ])
    if docs:
        lines = [
            f"- [{doc.doc.id}](docs/{doc.doc.id}.md) {one_line(doc.doc.title)} — {doc.doc.status}"
            for doc in docs
        ]
        blocks.append(["## Docs", "", *lines])
    return join_blocks(blocks)


def export_all(
    directory: Path, tasks: Mapping[str, Task], docs: list[DocFile], options: ExportOptions
) -> list[ExportedFile]:
    """Write board, tasks, docs and index under `directory`; return what was written.

    Args:
        directory: Where the files go.
        tasks: Every task by id.
        docs: The docs to export.
        options: What to show, and the project name and export time.

    Returns:
        One entry per file written, board first and index last.
    """
    ordered = [
        tasks[task_id]
        for task_id in sorted(tasks, key=id_sort_key)
        if options.shows(tasks[task_id])
    ]
    titles = {doc_file.doc.id: doc_file.doc.title for doc_file in docs}
    written = [ExportedFile("board.md", "board")]
    _write(directory, "board.md", board_markdown(tasks, options))
    for task in ordered:
        relative = f"tasks/{task.id}.md"
        _write(directory, relative, task_markdown(task, tasks, options, titles))
        written.append(ExportedFile(relative, "task", task.id))
    for doc_file in docs:
        relative = f"docs/{doc_file.doc.id}.md"
        _write(directory, relative, doc_markdown(doc_file, tasks, options, with_tasks=True))
        written.append(ExportedFile(relative, "doc", doc_file.doc.id))
    _write(directory, "index.md", _index(options, ordered, docs))
    written.append(ExportedFile("index.md", "index"))
    return written


def template_context(
    tasks: Mapping[str, Task], docs: list[DocFile], options: ExportOptions
) -> dict[str, Any]:
    """Return what a template sees: project, tasks and docs as JSON-shaped data, and the board.

    Args:
        tasks: Every task by id.
        docs: The docs to export.
        options: What to show, and the project name and export time.

    Returns:
        The template's variables: `project`, `exported_at`, `tasks`, `docs` and `board`.
    """
    ordered = sorted(tasks, key=id_sort_key)
    return {
        "project": options.project,
        "exported_at": options.exported_at.isoformat() if options.exported_at else None,
        "tasks": [
            tasks[task_id].model_dump(mode="json")
            for task_id in ordered
            if options.shows(tasks[task_id])
        ],
        "docs": [{**doc.doc.model_dump(mode="json"), "body": doc.body} for doc in docs],
        "board": board_markdown(tasks, options),
    }


def render_template(path: Path, context: Mapping[str, Any]) -> str:
    """Render the Jinja2 template at `path` with `context`.

    Args:
        path: The template file.
        context: The variables the template sees.

    Returns:
        The rendered text.

    Raises:
        TpError: `E_USAGE` when Jinja2 is not installed, or the template cannot be read or rendered.
    """
    try:
        import jinja2  # noqa: PLC0415 - optional extra, imported only when --template is used
    except ImportError as exc:
        raise TpError(
            ErrorCode.E_USAGE,
            f"--template needs Jinja2, which is not installed ({exc})",
            hint="install the extra: uv add 'taskplan[templates]'",
        ) from exc
    try:
        source = path.read_text(encoding="utf-8")
        environment = jinja2.Environment(autoescape=False, keep_trailing_newline=True)  # noqa: S701 - markdown, not HTML
        return environment.from_string(source).render(**context)
    except (OSError, jinja2.TemplateError) as exc:
        raise TpError(ErrorCode.E_USAGE, f"cannot render template {path}: {exc}") from exc
