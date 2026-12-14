"""The markdown form of `tp task brief`: the task, then what its refs and docs say, then the rest.

The task comes first, as `tp store export task` (or its blind form) renders it; the caller passes that
text in. Each section and doc body follows verbatim under a heading naming where it came from, so
an agent can tell the sources apart; then the paths to read, the done dependencies, and any ref the
brief could not follow, as an error line.
"""

from ..brief import Brief
from .mdtext import code_span, join_blocks, one_line

SHA_SHORT = 7


def _section_blocks(brief: Brief) -> list[list[str]]:
    """Return one block per section and per doc body."""
    blocks = [
        [f"## From {code_span(section.ref)}", "", section.text.rstrip("\n")]
        for section in brief.sections
    ]
    for doc in brief.docs:
        title = f"## Doc {doc.id} {one_line(doc.title)} ({code_span(doc.path)})"
        blocks.append([title, "", doc.text.rstrip("\n")])
    return blocks


def brief_markdown(brief: Brief, task_text: str) -> str:
    """Return the brief as markdown, after `task_text`, the task as the brief presents it.

    Args:
        brief: The brief to render.
        task_text: The task as the brief presents it, placed first.

    Returns:
        The brief as Markdown.
    """
    blocks: list[list[str]] = [[task_text.rstrip("\n")], *_section_blocks(brief)]
    if brief.also_read:
        blocks.append(["## Also read", "", *(f"- {code_span(path)}" for path in brief.also_read)])
    if brief.dependencies:
        lines = []
        for dep in brief.dependencies:
            merged = ", ".join(sha[:SHA_SHORT] for sha in dep.merged_in)
            suffix = f" — merged in {merged}" if merged else ""
            lines.append(f"- {dep.id} {one_line(dep.title)}{suffix}")
        blocks.append(["## Done dependencies", "", *lines])
    if brief.problems:
        lines = [
            f"- ERROR {code_span(problem.ref)}: {problem.message}" for problem in brief.problems
        ]
        blocks.append(["## Problems", "", *lines])
    return join_blocks(blocks)
