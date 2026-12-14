"""The blind view of a task: what it asks for, without what anyone thought while building it.

A verifier should judge the work against the task, not against the builder's reasoning.
`blind_view` keeps the title, description, acceptance criteria, verify command, refs and linked
docs, and nothing else: no notes, files, last verify, commit, branch, approval or status.
`tp task show --blind` prints it, and `tp store export task --blind` renders it (`blind_markdown`).
"""

import dataclasses
from collections.abc import Mapping

from .models import Task
from .render.mdtext import code_span, demote_headings, fenced, join_blocks, one_line


@dataclasses.dataclass(frozen=True)
class LinkedDoc:
    """A doc linked to a task: its id, title and repository path."""

    id: str
    title: str
    path: str


@dataclasses.dataclass(frozen=True)
class BlindTask:
    """A task reduced to what it asks for; the JSON shape of `tp task show --blind`."""

    id: str
    title: str
    description: str
    acceptance: list[str]
    verify: str | None
    refs: list[str]
    docs: list[LinkedDoc]


def blind_view(task: Task, docs: Mapping[str, LinkedDoc]) -> BlindTask:
    """Return the blind view of `task`; `docs` maps doc ids to what is known of each.

    Args:
        task: The task to show blind.
        docs: What is known of each linked doc, by doc id; an unknown doc gets an empty title.

    Returns:
        The view, holding only the task's ask and what it links to.
    """
    linked = [docs.get(doc_id, LinkedDoc(id=doc_id, title="", path="")) for doc_id in task.docs]
    return BlindTask(
        id=task.id,
        title=task.title,
        description=task.description,
        acceptance=list(task.acceptance),
        verify=task.verify,
        refs=list(task.refs),
        docs=linked,
    )


def _doc_line(doc: LinkedDoc) -> str:
    """Return one linked doc as a list item: id, title and path."""
    path = f" ({code_span(doc.path)})" if doc.path else ""
    return f"- {doc.id} {one_line(doc.title)}".rstrip() + path


def blind_markdown(view: BlindTask) -> str:
    """Return the blind view as markdown: the task's ask, sectioned like a full task export.

    Args:
        view: The blind view to render.

    Returns:
        The view as Markdown.
    """
    blocks: list[list[str]] = [[f"# {view.id} {one_line(view.title)}"]]
    if view.description.strip():
        blocks.append(["## Description", "", demote_headings(view.description.strip(), 2)])
    if view.acceptance:
        items = [f"- [ ] {one_line(item)}" for item in view.acceptance]
        blocks.append(["## Acceptance criteria", "", *items])
    if view.verify:
        blocks.append(["## Verify", "", *fenced(view.verify, "bash")])
    if view.refs:
        blocks.append(["## References", "", *(f"- {code_span(ref)}" for ref in view.refs)])
    if view.docs:
        blocks.append(["## Linked docs", "", *(_doc_line(doc) for doc in view.docs)])
    return join_blocks(blocks)
