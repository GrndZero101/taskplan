"""Every relative link in the README and docs/ names a file that exists, and a heading in it.

Flow: `_doc_files` lists README.md and every docs/ page but the design notes; `_links` reads a
page's markdown links outside code; `_problem` checks one link against `_anchors`, the GitHub
heading slugs of its target; the test collects every problem and lists them.
"""

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`[^`]*`")
EXTERNAL = ("http://", "https://", "mailto:")


@dataclass(frozen=True)
class Link:
    """One relative link: the page it is on, and its target as written."""

    page: Path
    target: str


def _doc_files(root: Path) -> list[Path]:
    """README.md and every docs/ page, leaving out the design notes in docs/superpowers/."""
    pages = [root / "README.md"]
    for page in sorted((root / "docs").rglob("*.md")):
        if "superpowers" not in page.relative_to(root).parts:
            pages.append(page)
    return pages


def _prose_lines(page: Path) -> list[str]:
    """The page's lines outside fenced code blocks."""
    lines = []
    in_fence = False
    for line in page.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return lines


def _links(page: Path) -> list[Link]:
    """Every relative markdown link on the page, outside code."""
    found = []
    for line in _prose_lines(page):
        prose = INLINE_CODE.sub("", line)
        for match in LINK.finditer(prose):
            target = match.group(1)
            if not target.startswith(EXTERNAL):
                found.append(Link(page, target))
    return found


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces as hyphens."""
    text = heading.replace("`", "").lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def _anchors(page: Path) -> set[str]:
    """The anchors of every heading on the page, with GitHub's -1, -2 for repeats."""
    seen: dict[str, int] = {}
    anchors = set()
    for line in _prose_lines(page):
        match = HEADING.match(line)
        if match is None:
            continue
        slug = _slug(match.group(1))
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        anchors.add(slug if count == 0 else f"{slug}-{count}")
    return anchors


def _problem(link: Link) -> str | None:
    """Why the link is broken, or None when its file and anchor both exist."""
    path_part, _, anchor = link.target.partition("#")
    target = (link.page.parent / path_part).resolve() if path_part else link.page
    if not target.exists():
        return f"{link.target}: no such file"
    if anchor and target.suffix == ".md" and anchor not in _anchors(target):
        return f"{link.target}: no heading #{anchor} in {target.name}"
    return None


def test_every_relative_link_resolves() -> None:
    problems = []
    for page in _doc_files(ROOT):
        for link in _links(page):
            problem = _problem(link)
            if problem is not None:
                problems.append(f"{page.relative_to(ROOT)}: {problem}")
    assert problems == [], "broken links:\n" + "\n".join(problems)


def test_a_missing_anchor_is_named(tmp_path: Path) -> None:
    page = tmp_path / "a.md"
    page.write_text(
        "# Top\n\n## The `tp ui` keys\n\n[ok](#the-tp-ui-keys) [bad](#nope)\n", encoding="utf-8"
    )
    problems = [_problem(link) for link in _links(page)]
    assert problems == [None, "#nope: no heading #nope in a.md"]


def test_a_link_inside_code_is_not_checked(tmp_path: Path) -> None:
    page = tmp_path / "a.md"
    page.write_text("```md\n[x](missing.md)\n```\n\n`[y](missing.md)`\n", encoding="utf-8")
    assert _links(page) == []
