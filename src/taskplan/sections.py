"""Cutting one section out of a markdown file, by the anchor a ref names.

A section runs from its heading to the next heading of the same or a higher level; headings inside
fenced code do not count (`refs.heading_index`). An anchor that is an explicit HTML `id`/`name`
rather than a heading runs from the line holding it to the next heading of any level.
"""

import dataclasses

from .refs import heading_index, html_anchors


@dataclasses.dataclass(frozen=True)
class Section:
    """A section of a markdown file: its heading's text (empty for an HTML anchor) and its text."""

    heading: str
    text: str


def _join(lines: list[str]) -> str:
    """Return `lines` as text, ending in one newline."""
    return "\n".join(lines).rstrip("\n") + "\n"


def _html_section(lines: list[str], anchor: str) -> Section | None:
    """Return the text from the line holding an HTML anchor to the next heading."""
    marker_line = next(
        (number for number, line in enumerate(lines) if anchor in html_anchors(line)), None
    )
    if marker_line is None:
        return None
    following = [heading.line for heading in heading_index(lines) if heading.line > marker_line]
    end = following[0] if following else len(lines)
    return Section(heading="", text=_join(lines[marker_line:end]))


def find_section(markdown: str, anchor: str) -> Section | None:
    """Return the section of `markdown` that `anchor` names, or None when nothing has it.

    Args:
        markdown: The document text.
        anchor: A heading's slug, or an HTML anchor's name.

    Returns:
        The heading and the text through to the next heading of the same or higher level, or None.
    """
    lines = markdown.splitlines()
    headings = heading_index(lines)
    for position, heading in enumerate(headings):
        if heading.slug != anchor:
            continue
        end = len(lines)
        for later in headings[position + 1 :]:
            if later.level <= heading.level:
                end = later.line
                break
        return Section(heading=heading.text, text=_join(lines[heading.line : end]))
    return _html_section(lines, anchor)
