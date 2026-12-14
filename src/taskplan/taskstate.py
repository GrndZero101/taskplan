"""The one state of a task, and the frontier a chain of open dependencies waits on.

`state_of` gives every task exactly one `State`, the first of the spec's table that applies
(docs/spec-tree.md, section 3). The tree, `tp mine`, the refusal hints, `tp status`, `tp task next` and
the hooks all read it, so no two of them can disagree about a task.

`frontier` walks from a set of open tasks through the ones that only wait (state `waiting`, and
milestones with open children) to the tasks where something can happen now, and sorts those into
buckets by who holds them. The walk is iterative and visits each id once. `frontier_text` writes
the buckets for a person, as the hint of an `E_DEPS_NOT_DONE` refusal does.
"""

import dataclasses
from collections.abc import Collection, Iterable, Mapping
from enum import StrEnum

from .models import CLOSED, Kind, Owner, Status, Task, id_sort_key
from .parked import is_parked, is_parked_milestone
from .transitions import (
    effective_owner,
    is_awaiting_approval,
    open_children,
    open_dependencies,
)


class State(StrEnum):
    """Where a task stands and who holds it, one per task."""

    done = "done"
    cancelled = "cancelled"
    parked = "parked"
    doing = "doing"
    needs_decision = "needs_decision"
    blocked = "blocked"
    stuck = "stuck"
    awaiting_approval = "awaiting_approval"
    waiting = "waiting"
    held = "held"
    human = "human"
    ready = "ready"


# The states in which a task waits on the owner, and on nothing else.
YOURS = frozenset({State.human, State.awaiting_approval, State.needs_decision})
AGENT = frozenset({State.ready, State.doing})


def cancelled_dependency(task: Task, tasks: Mapping[str, Task]) -> Task | None:
    """Return the first dependency of `task` that is cancelled, or None.

    Args:
        task: The task whose dependencies are checked.
        tasks: Every task, by id.

    Returns:
        The first cancelled dependency, or None when there is none.
    """
    for dep_id in task.depends_on:
        dep = tasks.get(dep_id)
        if dep is not None and dep.status is Status.cancelled:
            return dep
    return None


def _closed_or_blocked(task: Task) -> State | None:
    """Return the state of a closed, parked or blocked task, or the Parked milestone, else None."""
    if task.status is Status.done:
        return State.done
    if task.status is Status.cancelled:
        return State.cancelled
    if is_parked(task) or is_parked_milestone(task):
        return State.parked
    if task.status is Status.blocked:
        return State.needs_decision if task.needs_decision else State.blocked
    return None


def _is_waiting(task: Task, tasks: Mapping[str, Task]) -> bool:
    """Return True when `task` has open dependencies, or is a milestone with open children."""
    return bool(open_dependencies(task, tasks) or open_children(task, tasks))


def _open_state(task: Task, tasks: Mapping[str, Task], held: Collection[str]) -> State:
    """Return the state of a todo or doing task with no cancelled dependency."""
    human = effective_owner(task) is Owner.human
    if task.status is Status.doing:
        return State.human if human else State.doing
    if is_awaiting_approval(task, tasks):
        return State.awaiting_approval
    if _is_waiting(task, tasks):
        return State.waiting
    if task.id in held:
        return State.held
    return State.human if human else State.ready


def state_of(task: Task, tasks: Mapping[str, Task], held: Collection[str] = frozenset()) -> State:
    """Return the one state of `task`; `held` names the tasks waiting on another project.

    Args:
        task: The task to classify.
        tasks: Every task, by id.
        held: The ids of the tasks waiting on another project.

    Returns:
        The task's state.
    """
    fixed = _closed_or_blocked(task)
    if fixed is not None:
        return fixed
    if cancelled_dependency(task, tasks) is not None:
        return State.stuck
    return _open_state(task, tasks, held)


@dataclasses.dataclass(frozen=True)
class Frontier:
    """The tasks a chain waits on, where work can happen now, by who holds them; ids in order."""

    yours: list[str] = dataclasses.field(default_factory=list)
    agent: list[str] = dataclasses.field(default_factory=list)
    blocked: list[str] = dataclasses.field(default_factory=list)
    stuck: list[str] = dataclasses.field(default_factory=list)
    held: list[str] = dataclasses.field(default_factory=list)

    def is_empty(self) -> bool:
        """Return True when no bucket holds a task.

        Returns:
            True when every bucket is empty.
        """
        return not (self.yours or self.agent or self.blocked or self.stuck or self.held)


def _bucket(state: State) -> str:
    """Return the name of the frontier bucket a stopping state goes in."""
    if state in YOURS:
        return "yours"
    if state in AGENT:
        return "agent"
    return str(state)


def _onward(task: Task, tasks: Mapping[str, Task]) -> list[str]:
    """Return what a waiting task waits on: open dependencies, and a milestone's open children."""
    onward = open_dependencies(task, tasks)
    if task.kind is Kind.milestone:
        onward.extend(open_children(task, tasks))
    return onward


def frontier(start: Iterable[str], tasks: Mapping[str, Task], held: Collection[str]) -> Frontier:
    """Return the frontier behind the tasks `start` names.

    A task that only waits is walked through; any other open task stops the walk and lands in its
    bucket. An id naming no task, a closed task and a parked one are skipped.

    Args:
        start: The ids the chain waits on.
        tasks: Every task, by id.
        held: The ids of the tasks waiting on another project.

    Returns:
        The tasks the chain waits on, by bucket.
    """
    buckets: dict[str, list[str]] = {
        "yours": [],
        "agent": [],
        "blocked": [],
        "stuck": [],
        "held": [],
    }
    seen: set[str] = set()
    pending = list(start)
    while pending:
        task_id = pending.pop()
        task = tasks.get(task_id)
        if task_id in seen or task is None or task.status in CLOSED or is_parked(task):
            continue
        seen.add(task_id)
        state = state_of(task, tasks, held)
        if state is State.waiting:
            pending.extend(_onward(task, tasks))
            continue
        buckets[_bucket(state)].append(task_id)
    for ids in buckets.values():
        ids.sort(key=id_sort_key)
    return Frontier(**buckets)


def _parts(found: Frontier, held_entries: Mapping[str, list[str]]) -> list[str]:
    """Return one phrase per non-empty bucket; each held task gets its own, naming its waits."""
    labelled = (
        (found.yours, "yours, ready now"),
        (found.agent, "agent"),
        (found.blocked, "blocked"),
        (found.stuck, "stuck"),
    )
    parts = [f"{', '.join(ids)} ({label})" for ids, label in labelled if ids]
    for task_id in found.held:
        entries = ", ".join(held_entries.get(task_id, [])) or "another project"
        parts.append(f"{task_id} (waits on {entries})")
    return parts


def frontier_text(found: Frontier, held_entries: Mapping[str, list[str]]) -> str:
    """Return the frontier for a person: each bucket's ids and who holds them, joined by `and`.

    Args:
        found: The frontier to describe.
        held_entries: What each held task waits on, by task id.

    Returns:
        The frontier as a phrase; empty when it is empty.
    """
    parts = _parts(found, held_entries)
    if len(parts) <= 1:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"
