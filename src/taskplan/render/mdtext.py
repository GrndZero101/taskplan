"""Markdown text primitives: inline code, fences, table cells, heading demotion, dates.

Every function is pure and deterministic, so export output depends only on the store.
"""

import re
from datetime import datetime

_HEADING = re.compile(r"^(#{1,6})(\s)")
_FENCE_OPEN = re.compile(r"^(`{3,}|~{3,})")


def _longest_run(text: str, char: str = "`") -> int:
    """Return the length of the longest run of `char` in `text`."""
    runs = [len(match) for match in re.findall(re.escape(char) + "+", text)]
    return max(runs, default=0)


def code_span(text: str) -> str:
    """Return `text` as inline code, with enough backticks that none inside close it.

    Args:
        text: The text to wrap.

    Returns:
        The code span.
    """
    ticks = "`" * (_longest_run(text) + 1)
    padded = f" {text} " if text.startswith("`") or text.endswith("`") else text
    return f"{ticks}{padded}{ticks}"


def fenced(text: str, info: str = "") -> list[str]:
    """Return `text` as the lines of a fenced code block that its own backticks cannot close.

    Args:
        text: The block's content.
        info: The info string after the opening fence, such as a language.

    Returns:
        The opening fence, the content's lines, and the closing fence.
    """
    fence = "`" * max(3, _longest_run(text) + 1)
    body = text.rstrip("\n").split("\n") if text.strip() else []
    return [f"{fence}{info}", *body, fence]


def one_line(text: str) -> str:
    """Collapse whitespace, including newlines, so `text` fits on one markdown line.

    Args:
        text: The text to collapse.

    Returns:
        `text` with each run of whitespace replaced by one space.
    """
    return " ".join(text.split())


def cell(text: str) -> str:
    """Return `text` safe for a markdown table cell.

    Args:
        text: The cell's text.

    Returns:
        `text` on one line, with `|` escaped.
    """
    return one_line(text).replace("|", r"\|")


def table(headers: tuple[str, str], rows: list[tuple[str, str]]) -> list[str]:
    """Return the lines of a two-column markdown table.

    Args:
        headers: The two column headings.
        rows: The `(key, value)` pairs, one per row.

    Returns:
        The header row, the separator row and one line per row.
    """
    lines = [f"| {headers[0]} | {headers[1]} |", "| --- | --- |"]
    lines.extend(f"| {cell(key)} | {cell(value)} |" for key, value in rows)
    return lines


def demote_headings(text: str, levels: int) -> str:
    """Return `text` with every ATX heading outside code fences moved down `levels` (max h6).

    Args:
        text: The markdown to rewrite.
        levels: How many heading levels to move down.

    Returns:
        The rewritten markdown.
    """
    out: list[str] = []
    fence: str | None = None
    for line in text.split("\n"):
        opener = _FENCE_OPEN.match(line)
        if opener is not None:
            marker = opener.group(1)
            if fence is None:
                fence = marker
            elif marker.startswith(fence):
                fence = None
            out.append(line)
            continue
        if fence is None:
            line = _HEADING.sub(_Demote(levels), line)  # noqa: PLW2901 - rewriting the line is the point
        out.append(line)
    return "\n".join(out)


class _Demote:
    """A regex replacement adding `levels` hashes to a heading, capped at six."""

    def __init__(self, levels: int) -> None:
        """Remember how many levels to demote by."""
        self.levels = levels

    def __call__(self, match: re.Match[str]) -> str:
        """Return the demoted heading marker and the whitespace after it."""
        hashes = "#" * min(6, len(match.group(1)) + self.levels)
        return hashes + match.group(2)


def strip_leading_title(body: str, title: str) -> str:
    """Return `body` without a first-line `# title` heading that repeats `title`.

    Args:
        body: The markdown body.
        title: The title the heading may repeat.

    Returns:
        `body` minus that heading, or `body` unchanged when its first line is not one.
    """
    lines = body.lstrip("\n").split("\n")
    if lines and lines[0].strip().lstrip("#").strip() == title.strip() and lines[0].startswith("#"):
        return "\n".join(lines[1:]).lstrip("\n")
    return body


def day(value: datetime | None) -> str:
    """Return a date as `2026-11-20`, or an empty string.

    Args:
        value: The time, or `None`.

    Returns:
        The formatted date, or `""` for `None`.
    """
    return f"{value:%Y-%m-%d}" if value is not None else ""


def minute(value: datetime | None) -> str:
    """Return a time as `2026-11-20 05:00 UTC`, or an empty string.

    Args:
        value: The time, or `None`.

    Returns:
        The formatted time, or `""` for `None`.
    """
    return f"{value:%Y-%m-%d %H:%M} UTC" if value is not None else ""


def join_blocks(blocks: list[list[str]]) -> str:
    """Join blocks of lines with one blank line between them, ending with a single newline.

    Args:
        blocks: The blocks, each a list of lines; empty blocks are skipped.

    Returns:
        The joined text.
    """
    kept = [block for block in blocks if block]
    lines: list[str] = []
    for block in kept:
        if lines:
            lines.append("")
        lines.extend(block)
    return "\n".join(lines) + "\n"
