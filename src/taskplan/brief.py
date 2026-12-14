"""`tp task brief`: a task, plus the text of the doc sections it names, in one read.

An agent starting a task would otherwise run `tp task show` and then open every ref, reading whole
documents to find one section. `build_brief` gathers it all:

1. the refs to read: the task's own, then with `with_parent` its milestone's (`_refs_to_read`);
2. for each ref (`_read_ref`): a ref `tp store check` would report becomes a problem, shown in the brief
   rather than failing it; a markdown file with an anchor gives that section
   (`sections.find_section`); one without gives the whole file; any other file or a directory is
   only named, under "also read";
3. the body of each linked tp doc (`_doc_texts`);
4. one line per done dependency, with where it landed on `main_ref` when git can tell;
5. the included texts are fitted into `max_chars` (`budget.fit`), longest cut first.

The task itself is the caller's: its JSON as `tp task show` gives it, or the blind view.
"""

import dataclasses
from collections.abc import Mapping, Sequence
from pathlib import Path

from .budget import fit
from .commits import CommitIndex
from .docs import DocFile
from .models import Status, Task
from .refs import MARKDOWN_SUFFIXES, ref_problem, split_ref
from .sections import find_section


@dataclasses.dataclass(frozen=True)
class BriefSection:
    """The text a ref names: a section of a markdown file, or the whole file."""

    ref: str
    path: str
    anchor: str | None
    heading: str | None
    text: str
    cut_chars: int = 0


@dataclasses.dataclass(frozen=True)
class BriefDoc:
    """A linked tp doc and its body."""

    id: str
    title: str
    path: str
    text: str
    cut_chars: int = 0


@dataclasses.dataclass(frozen=True)
class BriefDependency:
    """A done dependency: its title and the main-line commits holding its work."""

    id: str
    title: str
    merged_in: list[str]


@dataclasses.dataclass(frozen=True)
class BriefProblem:
    """A ref or a doc link the brief could not follow, and why."""

    ref: str
    message: str


@dataclasses.dataclass(frozen=True)
class Brief:
    """The JSON shape of `tp task brief`."""

    task: object
    sections: list[BriefSection]
    docs: list[BriefDoc]
    also_read: list[str]
    dependencies: list[BriefDependency]
    problems: list[BriefProblem]


@dataclasses.dataclass(frozen=True)
class BriefSources:
    """Where a brief reads from: the repo root, every task, the docs, and git's index if any."""

    root: Path
    tasks: Mapping[str, Task]
    docs: Mapping[str, DocFile]
    index: CommitIndex | None = None


@dataclasses.dataclass
class _Gathered:
    """What reading the refs found, before fitting."""

    sections: list[BriefSection] = dataclasses.field(default_factory=list)
    also_read: list[str] = dataclasses.field(default_factory=list)
    problems: list[BriefProblem] = dataclasses.field(default_factory=list)


def _refs_to_read(task: Task, tasks: Mapping[str, Task], *, with_parent: bool) -> list[str]:
    """Return the task's refs, then its milestone's when asked, each once."""
    refs = list(task.refs)
    parent = tasks.get(task.parent) if with_parent and task.parent else None
    if parent is not None:
        refs.extend(ref for ref in parent.refs if ref not in refs)
    return refs


def _read_ref(task_id: str, ref: str, root: Path, found: _Gathered) -> None:
    """Add what one ref gives to `found`: a section, a path to read, or a problem."""
    problem = ref_problem(task_id, ref, root)
    if problem is not None:
        found.problems.append(BriefProblem(ref=ref, message=problem.message))
        return
    path, anchor = split_ref(ref)
    target = root / path
    if not target.is_file() or target.suffix.lower() not in MARKDOWN_SUFFIXES:
        found.also_read.append(ref)
        return
    text = target.read_text(encoding="utf-8", errors="replace")
    if not anchor:
        found.sections.append(BriefSection(ref, path, None, None, text))
        return
    section = find_section(text, anchor)
    if section is None:
        message = f"{task_id} ref {ref}: no section in {path} has the anchor #{anchor}"
        found.problems.append(BriefProblem(ref=ref, message=message))
        return
    found.sections.append(BriefSection(ref, path, anchor, section.heading or None, section.text))


def _doc_texts(task: Task, sources: BriefSources, found: _Gathered) -> list[BriefDoc]:
    """Return the body of each doc the task links; a missing one is a problem."""
    docs: list[BriefDoc] = []
    for doc_id in task.docs:
        doc_file = sources.docs.get(doc_id)
        if doc_file is None:
            message = f"{task.id} links missing doc {doc_id}"
            found.problems.append(BriefProblem(ref=doc_id, message=message))
            continue
        path = doc_file.path.relative_to(sources.root).as_posix()
        docs.append(BriefDoc(doc_id, doc_file.doc.title, path, doc_file.body))
    return docs


def _dependencies(task: Task, sources: BriefSources) -> list[BriefDependency]:
    """Return each done dependency's title and where its work landed."""
    found: list[BriefDependency] = []
    for dep_id in task.depends_on:
        dep = sources.tasks.get(dep_id)
        if dep is None or dep.status is not Status.done:
            continue
        merged = sources.index.merged_in(dep) if sources.index is not None else []
        found.append(BriefDependency(id=dep.id, title=dep.title, merged_in=merged))
    return found


def _fitted(
    sections: Sequence[BriefSection], docs: Sequence[BriefDoc], max_chars: int
) -> tuple[list[BriefSection], list[BriefDoc]]:
    """Return the sections and doc bodies cut to fit `max_chars` together."""
    texts = [item.text for item in sections] + [item.text for item in docs]
    where = [item.ref for item in sections] + [item.path for item in docs]
    fitted = fit(texts, where, max_chars)
    cut_sections = [
        dataclasses.replace(item, text=result.text, cut_chars=result.cut_chars)
        for item, result in zip(sections, fitted[: len(sections)], strict=True)
    ]
    cut_docs = [
        dataclasses.replace(item, text=result.text, cut_chars=result.cut_chars)
        for item, result in zip(docs, fitted[len(sections) :], strict=True)
    ]
    return cut_sections, cut_docs


@dataclasses.dataclass(frozen=True)
class BriefOptions:
    """How `tp task brief` was asked to read: the budget, and whether to add the milestone's refs."""

    max_chars: int
    with_parent: bool = False


def build_brief(task: Task, shown: object, sources: BriefSources, options: BriefOptions) -> Brief:
    """Return the brief for `task`; `shown` is the task as the brief presents it.

    Args:
        task: The task to brief.
        shown: The task as the brief presents it.
        sources: The tasks, docs and files to read from.
        options: The character budget, and whether to add the milestone's refs.

    Returns:
        The task, the sections and docs read within the budget, and any problems found.
    """
    found = _Gathered()
    for ref in _refs_to_read(task, sources.tasks, with_parent=options.with_parent):
        _read_ref(task.id, ref, sources.root, found)
    docs = _doc_texts(task, sources, found)
    sections, docs = _fitted(found.sections, docs, options.max_chars)
    return Brief(
        task=shown,
        sections=sections,
        docs=docs,
        also_read=found.also_read,
        dependencies=_dependencies(task, sources),
        problems=found.problems,
    )
