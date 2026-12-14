"""Plan, spec, ADR and note documents: markdown files with YAML frontmatter in `.plan/docs/`.

A doc file is `<id>-<slug>.md`:

    ---
    id: D-0001
    title: Auth spec
    kind: spec
    ...
    ---

    free markdown body

`split_frontmatter` and `render_doc_file` convert between that text and a `DocFile`; `DocStore`
lists, creates, links and saves them. A `DocStore` does no locking itself: callers that change a
doc do so inside `Store.transaction`, which holds the store's lock.
"""

import dataclasses
import re
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from .errors import ErrorCode, TpError, doc_not_found
from .models import Doc, DocKind, DocStatus, id_sort_key, utc_now
from .repo_ids import IdSource, LocalIds
from .store import atomic_write_text

FENCE = "---"
SLUG_MAX = 48
_NON_SLUG = re.compile(r"[^a-z0-9]+")


@dataclasses.dataclass
class DocFile:
    """A doc's frontmatter, its body, and the file it lives in."""

    doc: Doc
    body: str
    path: Path


def slugify(title: str) -> str:
    """Return a filename-safe slug of `title`, such as `auth-spec`.

    Args:
        title: The doc's title.

    Returns:
        The lower-case slug, cut to a maximum length; `doc` when nothing usable remains.
    """
    slug = _NON_SLUG.sub("-", title.lower()).strip("-")
    return slug[:SLUG_MAX].rstrip("-") or "doc"


def split_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """Return the YAML frontmatter mapping and the body of a markdown file.

    Text without a leading `---` line has no frontmatter: the mapping is empty and the body is
    the whole text.

    Args:
        text: The markdown file's text; CRLF line endings are accepted.

    Returns:
        The frontmatter mapping and the body, without the blank line after the closing `---`.

    Raises:
        ValueError: When the opening `---` is never closed.
        TypeError: When the frontmatter is not a YAML mapping.
    """
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith(FENCE + "\n"):
        return {}, normalized
    end = normalized.find("\n" + FENCE + "\n", len(FENCE))
    if end == -1:
        msg = "frontmatter opened with --- is never closed; add a closing --- line"
        raise ValueError(msg)
    raw = normalized[len(FENCE) + 1 : end]
    body = normalized[end + len(FENCE) + 2 :]
    loaded = yaml.safe_load(raw) or {}
    if not isinstance(loaded, dict):
        msg = f"frontmatter must be a mapping, not a {type(loaded).__name__}"
        raise TypeError(msg)
    return loaded, body.removeprefix("\n")


def render_doc_file(doc: Doc, body: str) -> str:
    """Return the full text of a doc file: frontmatter, a blank line, then the body.

    Args:
        doc: The doc's metadata, written as YAML frontmatter.
        body: The markdown body; surrounding whitespace is trimmed.

    Returns:
        The file text, ending in a newline.
    """
    data = doc.model_dump(mode="json")
    if data.get("status_since") is None:
        data.pop("status_since", None)  # unset in a doc older than the field: written as it was
    front = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return f"{FENCE}\n{front}{FENCE}\n\n{body.strip()}\n"


def parse_doc_file(path: Path) -> DocFile:
    """Read and validate the doc file at `path`, raising `E_CORRUPT` naming what is wrong.

    Args:
        path: The doc file to read.

    Returns:
        The validated doc, its body and its path.

    Raises:
        TpError: `E_CORRUPT` when the frontmatter is missing, malformed or fails validation.
    """
    try:
        front, body = split_frontmatter(path.read_text(encoding="utf-8"))
        doc = Doc.model_validate(front)
    except (ValueError, TypeError, yaml.YAMLError, ValidationError) as exc:
        raise TpError(
            ErrorCode.E_CORRUPT,
            f"{path} is not a valid doc: {exc}",
            details={"path": str(path)},
            hint="fix the YAML frontmatter at the top of the file",
        ) from exc
    return DocFile(doc=doc, body=body, path=path)


class DocStore:
    """The docs directory of one store."""

    def __init__(
        self, directory: Path, prefix: str = "D", allocator: IdSource | None = None
    ) -> None:
        """Wrap the docs in `directory`; new docs get ids with `prefix`.

        `allocator` hands out new ids; pass the store's (`Store.ids`) to number them per clone.
        Without one they are numbered from this directory alone.
        """
        self.directory = directory
        self.prefix = prefix
        self.allocator: IdSource = allocator if allocator is not None else LocalIds()

    def paths(self) -> list[Path]:
        """Return every doc file, sorted by id.

        Returns:
            The paths of the `.md` files in the docs directory; empty when it does not exist.
        """
        if not self.directory.is_dir():
            return []
        found = [path for path in self.directory.glob("*.md") if path.is_file()]
        return sorted(found, key=_path_sort_key)

    def all(self) -> list[DocFile]:
        """Return every doc, sorted by id.

        Returns:
            Each doc file, read and validated.
        """
        return [parse_doc_file(path) for path in self.paths()]

    def ids(self) -> set[str]:
        """Return the id of every doc file, read from file names without parsing them.

        Returns:
            The set of doc ids.
        """
        return {_id_from_path(path) for path in self.paths()}

    def get(self, doc_id: str) -> DocFile:
        """Return the doc with `doc_id`, or raise `E_NOT_FOUND`.

        Args:
            doc_id: The doc's id, e.g. `D-0001`.

        Returns:
            The doc, read from its file.

        Raises:
            TpError: `E_NOT_FOUND` when no doc file has the id.
        """  # noqa: DOC501, DOC502 - ruff reads `raise doc_not_found(...)` as a class; it's TpError
        for path in self.paths():
            if _id_from_path(path) == doc_id:
                return parse_doc_file(path)
        raise doc_not_found(doc_id)

    def save(self, doc_file: DocFile) -> None:
        """Write a doc back to its file atomically.

        Args:
            doc_file: The doc, its body and the path to write.
        """
        atomic_write_text(doc_file.path, render_doc_file(doc_file.doc, doc_file.body))

    def create(
        self, title: str, kind: DocKind, body: str, now: Callable[[], datetime] = utc_now
    ) -> DocFile:
        """Create a new draft doc and write it; return it.

        Args:
            title: The doc's title; its slug names the file.
            kind: What sort of doc this is.
            body: The markdown body.
            now: Gives the creation time; replaced in tests.

        Returns:
            The doc as written, with a fresh id.
        """
        (doc_id,) = self.allocator.reserve([self.prefix], self.ids())
        stamp = now()
        doc = Doc(id=doc_id, title=title, kind=kind, created_at=stamp, updated_at=stamp)
        path = self.directory / f"{doc_id}-{slugify(title)}.md"
        doc_file = DocFile(doc=doc, body=body, path=path)
        self.save(doc_file)
        return doc_file

    def link(
        self, doc_id: str, task_ids: Iterable[str], now: Callable[[], datetime] = utc_now
    ) -> DocFile:
        """Add `task_ids` to a doc's `tasks`, keeping order and skipping ones already there.

        Args:
            doc_id: The doc's id.
            task_ids: The task ids to link.
            now: Gives the update time; replaced in tests.

        Returns:
            The doc; unwritten and unchanged when every id was already linked.
        """
        doc_file = self.get(doc_id)
        tasks = list(doc_file.doc.tasks)
        added = [task_id for task_id in task_ids if task_id not in tasks]
        if not added:
            return doc_file
        tasks.extend(added)
        doc_file.doc = _updated_doc(doc_file.doc, {"tasks": tasks, "updated_at": now()})
        self.save(doc_file)
        return doc_file

    def set_status(
        self, doc_id: str, status: DocStatus, now: Callable[[], datetime] = utc_now
    ) -> DocFile:
        """Change a doc's status and write it.

        Args:
            doc_id: The doc's id.
            status: The new status.
            now: Gives the update time; replaced in tests.

        Returns:
            The doc; unwritten and unchanged when it already had `status`.
        """
        doc_file = self.get(doc_id)
        if doc_file.doc.status is status:
            return doc_file
        stamp = now()
        changes: dict[str, object] = {"status": status, "updated_at": stamp, "status_since": stamp}
        doc_file.doc = _updated_doc(doc_file.doc, changes)
        self.save(doc_file)
        return doc_file


def _updated_doc(doc: Doc, changes: dict[str, object]) -> Doc:
    """Return a validated copy of `doc` with `changes` applied."""
    data = doc.model_dump()
    data.update(changes)
    return Doc.model_validate(data)


def _id_from_path(path: Path) -> str:
    """Return the id at the start of a doc file name: `D-0001-auth.md` -> `D-0001`."""
    head, _, rest = path.stem.partition("-")
    number = rest.split("-", 1)[0]
    return f"{head}-{number}"


def _path_sort_key(path: Path) -> tuple[str, int]:
    """Return the sort key for a doc file: the id at the start of its name."""
    return id_sort_key(_id_from_path(path))


class UnsavedDocStore(DocStore):
    """A doc store that reads as usual and writes nothing: for a dry run that links docs."""

    def save(self, doc_file: DocFile) -> None:
        """Write nothing; a dry run reports what it would link, and leaves every doc as it was.

        Args:
            doc_file: The doc that would have been written.
        """
