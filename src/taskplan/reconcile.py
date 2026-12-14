"""The reconcile worksheet: each orphan with what it touches, and the milestones to file it under.

`worksheet` is the entry point. It takes `parents.orphans` and builds one `OrphanEntry` each with
`_entry`. That lists the orphan's dependencies and dependents as `Link`s (`_links`), and the placed
tasks that share one of its ref files (`_sharing_refs`), then counts the milestones of those
neighbours, each counted once, as `Hint`s (`_hints`), marking a closed milestone. `_summary` helps a
reader judge it: the first line of its description by `summary_line`, else its first acceptance
criterion, else its refs. `_milestone_entry` describes each open milestone, and `_note` says when
there are orphans but none is open, so the moves file must create one. The JSON of `tp plan reconcile`
is `dataclasses.asdict` of the `Worksheet`.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .models import CLOSED, Kind, Task, id_sort_key
from .parents import ParentMode, is_inbox, orphans
from .parked import is_parked_milestone
from .transitions import children_of, effective_owner


@dataclass(frozen=True)
class Link:
    """A task an orphan is linked to, by dependency or a shared ref, and the milestone it is in."""

    id: str
    milestone: str | None


@dataclass(frozen=True)
class Hint:
    """A milestone that `count` of an orphan's neighbours belong to; `--apply` takes only open ones."""

    milestone: str
    count: int
    closed: bool = False


@dataclass(frozen=True)
class OrphanEntry:
    """One orphan, with what a reader needs to decide its milestone."""

    id: str
    kind: str
    title: str
    status: str
    owner: str
    tags: list[str]
    files: list[str]
    summary: str
    depends_on: list[Link]
    dependents: list[Link]
    shares_refs: list[Link]
    hints: list[Hint]


@dataclass(frozen=True)
class MilestoneEntry:
    """An open milestone an orphan may be filed under."""

    id: str
    title: str
    tags: list[str]
    children: int
    inbox: bool


@dataclass(frozen=True)
class Worksheet:
    """The `require_parent` mode, the orphans, the open milestones and what to know first."""

    mode: str
    orphans: list[OrphanEntry]
    milestones: list[MilestoneEntry]
    note: str


NO_OPEN_MILESTONE = (
    "No milestone is open: create one under milestones: in the moves file and move orphans to "
    "its key, or move an orphan that fits nowhere to inbox, or one that is not for now to parked."
)


def summary_line(description: str, width: int = 120) -> str:
    """Return the first non-blank line of `description`, without markdown markers, cut to `width`.

    Args:
        description: A task's description.
        width: The most characters to return, the cut `…` included.

    Returns:
        The line, or an empty string when there is none.
    """
    for line in description.splitlines():
        text = line.strip().lstrip("#> ").strip()
        if not text:
            continue
        return text if len(text) <= width else text[: width - 1] + "…"
    return ""


def _summary(task: Task) -> str:
    """Return the line that best says what `task` is for: description, criterion, then refs."""
    described = summary_line(task.description)
    if described:
        return described
    if task.acceptance:
        return summary_line(task.acceptance[0])
    if task.refs:
        return summary_line("refs: " + ", ".join(task.refs))
    return ""


def _link(task_id: str, tasks: Mapping[str, Task]) -> Link:
    """Return a link to `task_id` and the milestone it is under, if any."""
    found = tasks.get(task_id)
    return Link(task_id, found.parent if found is not None else None)


def _links(ids: Iterable[str], tasks: Mapping[str, Task]) -> list[Link]:
    """Return a link for each of `ids`, in the order given."""
    return [_link(task_id, tasks) for task_id in ids]


def _ref_files(task: Task) -> set[str]:
    """Return the files `task` refs, each without its `#anchor`."""
    return {ref.partition("#")[0] for ref in task.refs}


def _sharing_refs(task: Task, tasks: Mapping[str, Task]) -> list[str]:
    """Return the ids of placed tasks that ref a file `task` refs too, in id order."""
    files = _ref_files(task)
    if not files:
        return []
    sharing = [
        other.id
        for other in tasks.values()
        if other.id != task.id and other.parent is not None and files & _ref_files(other)
    ]
    return sorted(sharing, key=id_sort_key)


def _hints(links: Iterable[Link], tasks: Mapping[str, Task]) -> list[Hint]:
    """Return the milestones of `links`, each task counted once: most first, then by id."""
    milestone_of = {link.id: link.milestone for link in links if link.milestone is not None}
    counts = Counter(milestone_of.values())
    ordered = sorted(counts.items(), key=_hint_order)
    return [Hint(milestone, count, _is_closed(milestone, tasks)) for milestone, count in ordered]


def _is_closed(milestone: str, tasks: Mapping[str, Task]) -> bool:
    """Return True when `milestone` is in `tasks` and closed."""
    found = tasks.get(milestone)
    return found is not None and found.status in CLOSED


def _hint_order(item: tuple[str, int]) -> tuple[int, tuple[str, int]]:
    """Return the sort key of a `(milestone, count)` pair: higher count first, then id."""
    milestone, count = item
    return (-count, id_sort_key(milestone))


def _entry(task: Task, tasks: Mapping[str, Task]) -> OrphanEntry:
    """Return the worksheet entry of one orphan."""
    dependent_ids = sorted(
        (other.id for other in tasks.values() if task.id in other.depends_on), key=id_sort_key
    )
    depends_on = _links(task.depends_on, tasks)
    dependents = _links(dependent_ids, tasks)
    shares_refs = _links(_sharing_refs(task, tasks), tasks)
    return OrphanEntry(
        id=task.id,
        kind=str(task.kind),
        title=task.title,
        status=str(task.status),
        owner=str(effective_owner(task)),
        tags=list(task.tags),
        files=list(task.files),
        summary=_summary(task),
        depends_on=depends_on,
        dependents=dependents,
        shares_refs=shares_refs,
        hints=_hints([*depends_on, *dependents, *shares_refs], tasks),
    )


def _milestone_entry(milestone: Task, tasks: Mapping[str, Task]) -> MilestoneEntry:
    """Return the worksheet entry of one open milestone."""
    children = len(children_of(milestone.id, tasks))
    return MilestoneEntry(
        milestone.id, milestone.title, list(milestone.tags), children, is_inbox(milestone)
    )


def worksheet(tasks: Mapping[str, Task], mode: ParentMode) -> Worksheet:
    """Return the worksheet: every orphan, and every open milestone but the Parked one.

    An orphan is parked by moving it to `parked`, never to the Parked milestone's id.

    Args:
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Returns:
        The worksheet, orphans and milestones in id order.
    """
    open_milestones = [
        task
        for task in tasks.values()
        if task.kind is Kind.milestone
        and task.status not in CLOSED
        and not is_parked_milestone(task)
    ]
    open_milestones.sort(key=_by_id)
    entries = [_entry(task, tasks) for task in orphans(tasks)]
    milestones = [_milestone_entry(task, tasks) for task in open_milestones]
    return Worksheet(
        mode=mode, orphans=entries, milestones=milestones, note=_note(entries, milestones)
    )


def _note(entries: list[OrphanEntry], milestones: list[MilestoneEntry]) -> str:
    """Return what a reader must know before placing `entries`, or an empty string."""
    if entries and not milestones:
        return NO_OPEN_MILESTONE
    return ""


def _by_id(task: Task) -> tuple[str, int]:
    """Return the sort key of `task`: its id, numerically."""
    return id_sort_key(task.id)
