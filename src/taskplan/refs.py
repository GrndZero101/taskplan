"""References from a task to the repository's own files, such as `docs/04-design.md#caching`.

A ref is a path relative to the repository root, with an optional `#anchor`, stored with `/`
separators whatever the platform (`normalize_ref`, applied by the `Task` model on every load and
change). `tp store check` resolves each one (`ref_problems`):

1. `split_ref` separates the path from the anchor;
2. `_outside` rejects a path that leaves the repository, through `..` or by being absolute;
3. a path naming nothing is reported missing;
4. in a markdown file, the anchor must be one GitHub would give a heading there (`heading_slugs`,
   which renders each heading's text with `_heading_text` and slugs it with `github_slug`), or an
   explicit `id`/`name` anchor in the file's HTML. Anchors into other files, such as a line
   anchor `#L10` into source, are not checked.

`heading_index` lists each heading outside fenced code with its line, level and slug, numbered as
GitHub numbers repeats; `tp task brief` uses it to cut a section out of a file (`sections.py`).
"""

import dataclasses
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from .errors import ErrorCode, TpError
from .graph import Problem
from .models import Task, id_sort_key, normalize_ref

MARKDOWN_SUFFIXES = frozenset({".md", ".markdown"})
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_HTML_TAG = re.compile(r"<[^>]+>")
_HTML_ANCHOR = re.compile(r"""<[^>]*\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_NOT_SLUG = re.compile(r"[^\w\- ]")


def split_ref(ref: str) -> tuple[str, str]:
    """Return a ref's path and its anchor, which is empty when there is none.

    Args:
        ref: A ref, `path` or `path#anchor`.

    Returns:
        The path and the anchor.
    """
    path, _, anchor = ref.partition("#")
    return path, anchor


def github_slug(text: str) -> str:
    """Return the anchor GitHub gives a heading whose rendered text is `text`.

    Args:
        text: The heading's rendered text.

    Returns:
        The anchor, without a repeat suffix.
    """
    return _NOT_SLUG.sub("", text.strip().lower()).replace(" ", "-")


def _heading_text(markdown: str) -> str:
    """Return a heading's text as rendered: link text kept, markup and tags dropped."""
    text = _LINK.sub(r"\1", markdown)
    text = _HTML_TAG.sub("", text)
    return text.replace("`", "").replace("*", "")


@dataclasses.dataclass(frozen=True)
class Heading:
    """One heading of a markdown file: the line it starts on, its level, text and anchor."""

    line: int
    level: int
    text: str
    slug: str = ""


def _fence_state(line: str, fence: str | None) -> tuple[bool, str | None]:
    """Return whether `line` opens or closes a fence, and the fence open after it."""
    opener = _FENCE.match(line)
    if opener is None:
        return False, fence
    marker = opener.group(1)
    if fence is None:
        return True, marker
    return True, None if marker.startswith(fence) else fence


def _raw_headings(lines: list[str]) -> list[Heading]:
    """Return every ATX and setext heading outside fenced code, in order, without slugs."""
    found: list[Heading] = []
    fence: str | None = None
    previous = ""
    for number, line in enumerate(lines):
        is_fence, fence = _fence_state(line, fence)
        if is_fence or fence is not None:
            previous = ""
            continue
        atx = _ATX.match(line)
        if atx is not None:
            found.append(Heading(number, len(atx.group(1)), atx.group(2) or ""))
        elif _SETEXT.match(line) and previous.strip():
            level = 1 if line.strip().startswith("=") else 2
            found.append(Heading(number - 1, level, previous.strip()))
        previous = line if atx is None else ""
    return found


def heading_index(lines: list[str]) -> list[Heading]:
    """Return the headings of a markdown file's `lines` with their GitHub anchors.

    A repeated slug gets `-1`, `-2` and so on, as GitHub numbers them.

    Args:
        lines: The file's lines.

    Returns:
        The headings, in order, each with its `slug`.
    """
    indexed: list[Heading] = []
    seen: dict[str, int] = {}
    for heading in _raw_headings(lines):
        base = github_slug(_heading_text(heading.text))
        count = seen.get(base, 0)
        seen[base] = count + 1
        slug = base if count == 0 else f"{base}-{count}"
        indexed.append(dataclasses.replace(heading, slug=slug))
    return indexed


def html_anchors(markdown: str) -> list[str]:
    """Return the explicit `id`/`name` anchors in a markdown file's HTML.

    Args:
        markdown: The file's text.

    Returns:
        The anchor names, in order.
    """
    return _HTML_ANCHOR.findall(markdown)


def heading_slugs(markdown: str) -> set[str]:
    """Return every anchor GitHub generates for the headings of `markdown`, plus HTML anchors.

    Args:
        markdown: The file's text.

    Returns:
        Every anchor a ref to the file can name.
    """
    slugs: set[str] = set(html_anchors(markdown))
    slugs.update(heading.slug for heading in heading_index(markdown.splitlines()))
    return slugs


def _outside(path: str, root: Path) -> bool:
    """Return True when `path` resolves to somewhere outside the repository at `root`."""
    target = (root / path).resolve()
    return not target.is_relative_to(root.resolve())


def ref_problem(task_id: str, ref: str, root: Path) -> Problem | None:
    """Return what is wrong with one ref of `task_id`, or None when it resolves.

    Args:
        task_id: The task holding the ref.
        ref: The ref, `path` or `path#anchor`.
        root: The repository root the path is relative to.

    Returns:
        The problem, or None when the ref resolves.
    """
    path, anchor = split_ref(ref)
    if Path(path).is_absolute() or _outside(path, root):
        return Problem("ref-outside", task_id, f"{task_id} ref {ref} is outside the repository")
    target = root / path
    if not target.exists():
        return Problem("ref-missing", task_id, f"{task_id} ref {ref}: {path} does not exist")
    if not anchor or not target.is_file() or target.suffix.lower() not in MARKDOWN_SUFFIXES:
        return None
    if anchor in heading_slugs(target.read_text(encoding="utf-8", errors="replace")):
        return None
    message = f"{task_id} ref {ref}: no heading in {path} has the anchor #{anchor}"
    return Problem("ref-anchor", task_id, message)


def ref_problems(tasks: Mapping[str, Task], root: Path) -> list[Problem]:
    """Return a problem for every ref, of every task, that does not resolve under `root`.

    Args:
        tasks: Every task in the store, by id.
        root: The repository root the refs are relative to.

    Returns:
        The problems, tasks in id order.
    """
    problems: list[Problem] = []
    for task_id in sorted(tasks, key=id_sort_key):
        for ref in tasks[task_id].refs:
            problem = ref_problem(task_id, ref, root)
            if problem is not None:
                problems.append(problem)
    return problems


def without(refs: Iterable[str], removed: Iterable[str]) -> list[str]:
    """Return `refs` less every ref in `removed`, compared after normalizing.

    Args:
        refs: The refs to filter.
        removed: The refs to drop.

    Returns:
        The refs that remain, in order.

    Raises:
        TpError: `E_USAGE` when a ref in `removed` cannot be normalized.
    """
    dropped: set[str] = set()
    for ref in removed:
        try:
            dropped.add(normalize_ref(ref))
        except ValueError as exc:
            raise TpError(ErrorCode.E_USAGE, f"--rm-ref {ref!r}: {exc}") from exc
    return [ref for ref in refs if ref not in dropped]
