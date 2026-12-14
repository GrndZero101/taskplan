"""Whole-store consistency: dependency cycles, dangling references and nesting rules.

`find_cycle` is used before any change that adds a dependency; `check_tasks` is what `tp store check`
reports. Both work on a `{id: Task}` mapping and never touch the disk.
"""

import dataclasses
from collections.abc import Collection, Mapping

from .errors import ErrorCode, TpError
from .models import CLOSED, Kind, Status, Task, id_sort_key
from .parked import is_parked, is_parked_milestone, parked_dependencies


@dataclasses.dataclass(frozen=True)
class Problem:
    """One inconsistency `tp store check` found."""

    code: str
    target: str
    message: str


def _dependency_edges(tasks: Mapping[str, Task]) -> dict[str, list[str]]:
    """Return each task's dependencies that exist in `tasks`, sorted, for deterministic search."""
    edges: dict[str, list[str]] = {}
    for task_id, task in tasks.items():
        present = [dep for dep in task.depends_on if dep in tasks]
        edges[task_id] = sorted(present, key=id_sort_key)
    return edges


def _walk_from(start: str, edges: dict[str, list[str]], finished: set[str]) -> list[str] | None:
    """Return the first cycle a depth-first search from `start` finds, as a list of ids, else None.

    Iterative, so a long chain of dependencies cannot hit the recursion limit.
    """
    path: list[str] = [start]
    on_path: set[str] = {start}
    iterators = [iter(edges.get(start, []))]
    while iterators:
        nxt = next(iterators[-1], None)
        if nxt is None:
            done_id = path.pop()
            on_path.discard(done_id)
            finished.add(done_id)
            iterators.pop()
            continue
        if nxt in on_path:
            return [*path[path.index(nxt) :], nxt]
        if nxt in finished:
            continue
        path.append(nxt)
        on_path.add(nxt)
        iterators.append(iter(edges.get(nxt, [])))
    return None


def find_cycle(tasks: Mapping[str, Task]) -> list[str] | None:
    """Return one dependency cycle as `[a, b, ..., a]`, or None when the graph is acyclic.

    Args:
        tasks: Every task in the store, by id.

    Returns:
        The ids around the cycle, first id repeated at the end, or None.
    """
    edges = _dependency_edges(tasks)
    finished: set[str] = set()
    for start in sorted(edges, key=id_sort_key):
        if start in finished:
            continue
        cycle = _walk_from(start, edges, finished)
        if cycle is not None:
            return cycle
    return None


def ensure_acyclic(tasks: Mapping[str, Task]) -> None:
    """Raise `E_VALIDATION` naming the cycle if the dependencies form one.

    Args:
        tasks: Every task in the store, by id.

    Raises:
        TpError: `E_VALIDATION` when the dependencies form a cycle.
    """
    cycle = find_cycle(tasks)
    if cycle is None:
        return
    chain = " -> ".join(cycle)
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"dependency cycle: {chain}",
        details={"cycle": cycle},
        hint="remove one of the dependencies with `tp task edit ID --rm-dep DEP`",
    )


def _link_problems(
    task: Task, tasks: Mapping[str, Task], doc_ids: Collection[str]
) -> list[Problem]:
    """Return the dependencies and doc links of one task that name nothing."""
    problems = [
        Problem("dangling-dep", task.id, f"{task.id} depends on missing {dep}")
        for dep in task.depends_on
        if dep not in tasks
    ]
    problems.extend(
        Problem("dangling-doc", task.id, f"{task.id} links missing doc {doc_id}")
        for doc_id in task.docs
        if doc_id not in doc_ids
    )
    problems.extend(
        Problem("dangling-replacement", task.id, f"{task.id} was replaced by missing {other}")
        for other in task.replaced_by
        if other not in tasks
    )
    return problems


def _parent_problems(task: Task, tasks: Mapping[str, Task]) -> list[Problem]:
    """Return a missing parent, a parent that is not a milestone, or a nested milestone."""
    if task.parent is None:
        return []
    problems: list[Problem] = []
    parent = tasks.get(task.parent)
    if parent is None:
        message = f"{task.id} has missing parent {task.parent}"
        problems.append(Problem("dangling-parent", task.id, message))
    elif parent.kind is not Kind.milestone:
        message = f"{task.id}'s parent {parent.id} is a {parent.kind}, not a milestone"
        problems.append(Problem("parent-not-milestone", task.id, message))
    if task.kind is Kind.milestone:
        message = f"milestone {task.id} has a parent; nesting is one level only"
        problems.append(Problem("nested-milestone", task.id, message))
    return problems


def _state_problems(task: Task, tasks: Mapping[str, Task]) -> list[Problem]:
    """Return what is wrong with a done task: open dependencies, open children, no approval."""
    if task.status is not Status.done:
        return []
    problems: list[Problem] = []
    if task.kind is Kind.checkpoint and task.approval is None:
        message = (
            f"checkpoint {task.id} is done but has no approval; it closes only by `tp task approve`"
        )
        problems.append(Problem("unapproved-checkpoint", task.id, message))
    for dep in task.depends_on:
        dep_task = tasks.get(dep)
        if dep_task is not None and dep_task.status is not Status.done:
            message = f"{task.id} is done but {dep} is {dep_task.status}"
            problems.append(Problem("done-before-dep", task.id, message))
    if task.kind is not Kind.milestone:
        return problems
    problems.extend(
        Problem(
            "done-with-open-child",
            task.id,
            f"milestone {task.id} is done but {child.id} is {child.status}",
        )
        for child in tasks.values()
        if child.parent == task.id and child.status not in CLOSED
    )
    return problems


def _parked_problems(task: Task, tasks: Mapping[str, Task]) -> list[Problem]:
    """Return an open task's dependency on the Parked milestone, or, unparked, on a parked task."""
    if task.status in CLOSED:
        return []
    problems = [
        Problem("parked-dependency", task.id, f"{task.id} depends on the Parked milestone {dep}")
        for dep in task.depends_on
        if dep in tasks and is_parked_milestone(tasks[dep])
    ]
    if is_parked(task):
        return problems
    problems.extend(
        Problem("parked-dependency", task.id, f"{task.id} depends on parked {dep}; unpark {dep}")
        for dep in parked_dependencies(task, tasks)
    )
    return problems


def check_tasks(tasks: Mapping[str, Task], doc_ids: Collection[str]) -> list[Problem]:
    """Return every problem in the store, in id order, cycles last.

    Args:
        tasks: Every task in the store, by id.
        doc_ids: The ids of the docs that exist, for checking each task's doc links.

    Returns:
        The problems found.
    """
    problems: list[Problem] = []
    for task_id in sorted(tasks, key=id_sort_key):
        task = tasks[task_id]
        problems.extend(_link_problems(task, tasks, doc_ids))
        problems.extend(_parent_problems(task, tasks))
        problems.extend(_state_problems(task, tasks))
        problems.extend(_parked_problems(task, tasks))
    cycle = find_cycle(tasks)
    if cycle is not None:
        problems.append(Problem("cycle", cycle[0], "dependency cycle: " + " -> ".join(cycle)))
    return problems
