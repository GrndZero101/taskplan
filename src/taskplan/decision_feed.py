"""The decisions feed: what `tp question decisions` lists, the TUI's Decisions tab reads, and agents serve.

`build_feed` walks one store's items and makes a `DecisionEntry` of each decision (`_entry`):
those waiting on the owner, or with `include_all` every one. It orders them by `_order`: blocking
first, then by how much the item frees (`frees.frees_counts`, as `tp mine` ranks), then priority,
project and id, then the decision's number. `merge_feeds` orders several projects' feeds as one.
`feed_data` is the JSON contract, and `waiting_counts` the counts `tp status`, `tp mine` and the
session brief show.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .decisions import DecisionState, state_of, task_decisions, waits_on_owner
from .frees import frees_counts
from .models import DecisionMode, Option, Question, Status, Task, id_sort_key


@dataclass(frozen=True)
class DecisionEntry:
    """One decision as the feed shows it, with what the owner needs to settle it."""

    id: str
    project: str | None
    title: str
    n: int
    question: str
    context: str | None
    options: tuple[Option, ...]
    recommended: str | None
    mode: DecisionMode
    state: DecisionState
    status: Status
    commit: str | None
    frees: int
    priority: int
    answer: str | None


@dataclass(frozen=True)
class DecisionCounts:
    """How many decisions wait on the owner, and how many of those hold work."""

    waiting: int = 0
    blocking: int = 0


def _entry(
    task: Task, question: Question, frees: Mapping[str, int], project: str | None
) -> DecisionEntry:
    """Return the feed entry of one decision on `task`."""
    task_id = f"{project}:{task.id}" if project else task.id
    return DecisionEntry(
        id=task_id,
        project=project,
        title=task.title,
        n=question.n,
        question=question.text,
        context=question.context,
        options=tuple(question.options),
        recommended=question.recommended,
        mode=question.mode or DecisionMode.provisional,
        state=state_of(question),
        status=task.status,
        commit=task.commit if task.status is Status.done else None,
        frees=frees.get(task.id, 0),
        priority=task.priority,
        answer=question.answer,
    )


def _order(entry: DecisionEntry) -> tuple[bool, int, int, str, tuple[str, int], int]:
    """Return the sort key: blocking first, then frees (most first), priority, project, id, n."""
    bare = entry.id.rpartition(":")[2]
    blocking = entry.mode is DecisionMode.blocking
    return (
        not blocking,
        -entry.frees,
        entry.priority,
        entry.project or "",
        id_sort_key(bare),
        entry.n,
    )


def build_feed(
    tasks: Mapping[str, Task], project: str | None = None, *, include_all: bool = False
) -> list[DecisionEntry]:
    """Return one store's decisions, those waiting on the owner unless `include_all`, in order.

    Args:
        tasks: Every task in the store, by id.
        project: The store's project name, which qualifies each id; None for an unnamed store.
        include_all: Also list delegated and settled decisions.

    Returns:
        The entries, blocking first, then by what the item frees.
    """
    frees = frees_counts(tasks)
    entries: list[DecisionEntry] = []
    for task in tasks.values():
        for question in task_decisions(task):
            if include_all or waits_on_owner(question):
                entries.append(_entry(task, question, frees, project))
    return sorted(entries, key=_order)


def merge_feeds(feeds: Iterable[list[DecisionEntry]]) -> list[DecisionEntry]:
    """Return several projects' feeds as one, in feed order.

    Args:
        feeds: Each project's entries.

    Returns:
        Every entry, ordered as one feed.
    """
    merged: list[DecisionEntry] = []
    for feed in feeds:
        merged.extend(feed)
    return sorted(merged, key=_order)


def entry_data(entry: DecisionEntry) -> dict[str, Any]:
    """Return one entry as JSON: what an agent builds a multiple-choice question from.

    Args:
        entry: The entry.

    Returns:
        Its fields, options as `{key, label, cost}`, enums as their values.
    """
    return {
        "id": entry.id,
        "project": entry.project,
        "title": entry.title,
        "n": entry.n,
        "question": entry.question,
        "context": entry.context,
        "options": [option.model_dump(mode="json") for option in entry.options],
        "recommended": entry.recommended,
        "mode": str(entry.mode),
        "state": str(entry.state),
        "status": str(entry.status),
        "commit": entry.commit,
        "frees": entry.frees,
        "priority": entry.priority,
        "answer": entry.answer,
    }


def feed_data(entries: Iterable[DecisionEntry]) -> list[dict[str, Any]]:
    """Return the feed as JSON, one object per entry.

    Args:
        entries: The feed.

    Returns:
        `entry_data` of each entry, in order.
    """
    return [entry_data(entry) for entry in entries]


def waiting_counts(tasks: Iterable[Task]) -> DecisionCounts:
    """Return how many decisions wait on the owner, and how many of those are blocking.

    Args:
        tasks: The tasks to count over.

    Returns:
        The two counts.
    """
    waiting = 0
    blocking = 0
    for task in tasks:
        for question in task_decisions(task):
            if not waits_on_owner(question):
                continue
            waiting += 1
            if question.mode is DecisionMode.blocking:
                blocking += 1
    return DecisionCounts(waiting, blocking)
