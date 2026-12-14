"""Cancelled dependencies: moving dependents onto replacement tasks, and saying how to fix one.

A cancelled dependency is never done, so a task depending on one can never start. Two cases:
the work was **replaced** (it moved to other tasks) or **dropped** (it will never happen).

Replaced, through `tp task cancel ID --replaced-by T-X`: `check_replacements` refuses a bad
replacement before anything changes; the command cancels the task (`lifecycle.cancel_replaced`,
which records `replaced_by`); then `move_dependents` finds each open dependent (`open_dependents`),
rewrites its `depends_on` in place (`moved_dependencies`), notes why, and checks the whole graph
is still acyclic. All of it runs in one transaction, so any refusal writes nothing.

Dropped: nothing moves. `cancelled_dependencies` reports each open task still depending on a
cancelled one, for `tp task cancel` and `tp store check`, and `refusal_hint` turns the same fix (`fix_text`)
into the hint of an `E_DEPS_NOT_DONE` refusal.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime

from .errors import ErrorCode, TpError
from .graph import Problem, ensure_acyclic
from .models import CLOSED, Note, Status, Task, id_sort_key
from .parked import is_parked, is_parked_milestone
from .store import Transaction

CANCELLED_DEPENDENCY = "cancelled-dependency"


def open_dependents(task_id: str, tasks: Mapping[str, Task]) -> list[str]:
    """Return the open tasks whose dependencies include `task_id`, in id order.

    Args:
        task_id: The task being depended on.
        tasks: Every task in the store, by id.

    Returns:
        The ids of the dependents that are not closed.
    """
    found = [
        task.id
        for task in tasks.values()
        if task_id in task.depends_on and task.status not in CLOSED
    ]
    return sorted(found, key=id_sort_key)


def moved_dependencies(
    depends_on: list[str], cancelled: str, replacements: Sequence[str], owner: str
) -> list[str]:
    """Return `depends_on` with `cancelled` replaced in place by `replacements`.

    A replacement already present, or the dependent `owner` itself, is not added. When `owner` is
    one of the replacements, `cancelled` is only dropped: the pieces of a split are peers, and
    none should come to wait on another.

    Args:
        depends_on: The dependent's current dependencies.
        cancelled: The cancelled dependency to replace.
        replacements: The tasks the work moved to.
        owner: The id of the dependent being rewritten.

    Returns:
        The new dependency list, with no repeats.
    """
    peers = owner in replacements
    moved: list[str] = []
    for dep in depends_on:
        if dep != cancelled:
            if dep not in moved:
                moved.append(dep)
            continue
        if peers:
            continue
        for replacement in replacements:
            if replacement != owner and replacement not in depends_on and replacement not in moved:
                moved.append(replacement)
    return moved


def check_replacements(
    task_id: str, replacements: Sequence[str], tasks: Mapping[str, Task]
) -> None:
    """Raise `E_USAGE` for a replacement that is the task itself, missing, cancelled or parked.

    Args:
        task_id: The task being cancelled.
        replacements: The tasks the work moves to.
        tasks: Every task in the store, by id.

    Raises:
        TpError: `E_USAGE` when a replacement is the task itself, does not exist, is cancelled,
            or is parked, as open dependents would then wait on parked work.
    """
    for replacement in replacements:
        if replacement == task_id:
            message = f"{task_id} cannot replace itself"
        elif replacement not in tasks:
            message = f"replacement {replacement} does not exist"
        elif tasks[replacement].status is Status.cancelled:
            message = f"replacement {replacement} is cancelled"
        elif is_parked(tasks[replacement]) or is_parked_milestone(tasks[replacement]):
            message = f"replacement {replacement} is parked; unpark it first, or name another"
        else:
            continue
        raise TpError(
            ErrorCode.E_USAGE,
            message,
            details={"id": task_id, "replacement": replacement},
            hint="name the open or done task(s) the work moved to with --replaced-by",
        )


def move_dependents(
    tx: Transaction, task_id: str, replacements: Sequence[str], stamp: datetime
) -> list[str]:
    """Move every open dependent of `task_id` onto `replacements`; return their ids.

    Args:
        tx: The open transaction the edits are written in.
        task_id: The cancelled task.
        replacements: The tasks the work moved to.
        stamp: The time recorded on each dependent's note and `updated_at`.

    Returns:
        The ids of the dependents that were rewritten.
    """
    dependents = open_dependents(task_id, tx.tasks)
    note = f"dependency {task_id} was cancelled; moved to {', '.join(replacements)}"
    for dependent_id in dependents:
        dependent = tx.get(dependent_id)
        depends_on = moved_dependencies(dependent.depends_on, task_id, replacements, dependent_id)
        changes = {
            "depends_on": depends_on,
            "notes": [*dependent.notes, Note(ts=stamp, text=note)],
            "updated_at": stamp,
        }
        tx.replace(dependent.updated(changes), "edit")
    ensure_acyclic(tx.tasks)
    return dependents


def fix_text(dependent: str, cancelled: Task) -> str:
    """Return how to fix `dependent` waiting on the cancelled task: the edit to run.

    Args:
        dependent: The id of the task waiting on `cancelled`.
        cancelled: The cancelled task.

    Returns:
        A `tp task edit` command, with `--add-dep` for each replacement when there are any.
    """
    if cancelled.replaced_by:
        adds = " ".join(f"--add-dep {other}" for other in cancelled.replaced_by)
        return f"`tp task edit {dependent} --rm-dep {cancelled.id} {adds}`"
    return (
        f"`tp task edit {dependent} --rm-dep {cancelled.id}`, "
        f"or cancel {dependent} too if it no longer makes sense"
    )


def cancelled_dependencies(tasks: Mapping[str, Task], only: str | None = None) -> list[Problem]:
    """Return a warning for each open task depending on a cancelled one, in dependent id order.

    With `only`, just the warnings about depending on that cancelled task.

    Args:
        tasks: Every task in the store, by id.
        only: A cancelled task's id to report on; None reports on all.

    Returns:
        One `cancelled-dependency` problem per open task and cancelled dependency.
    """
    problems: list[Problem] = []
    for task_id in sorted(tasks, key=id_sort_key):
        task = tasks[task_id]
        if task.status in CLOSED:
            continue
        for dep_id in task.depends_on:
            dep = tasks.get(dep_id)
            if dep is None or dep.status is not Status.cancelled or only not in {None, dep_id}:
                continue
            message = f"{task.id} depends on cancelled {dep.id}; {fix_text(task.id, dep)}"
            problems.append(Problem(CANCELLED_DEPENDENCY, task.id, message))
    return problems


def refusal_hint(
    task: Task, pending: list[str], tasks: Mapping[str, Task], default: str
) -> tuple[str, list[str]]:
    """Return the hint for refusing `task` over `pending`, and the cancelled ids among them.

    Args:
        task: The task being refused.
        pending: The ids of its dependencies that are not done.
        tasks: Every task in the store, by id.
        default: The hint to use when none of `pending` is cancelled.

    Returns:
        The hint, and the pending ids that are cancelled.
    """
    cancelled = [
        dep_id for dep_id in pending if dep_id in tasks and tasks[dep_id].status is Status.cancelled
    ]
    if not cancelled:
        return default, []
    fixes = "; ".join(fix_text(task.id, tasks[dep_id]) for dep_id in cancelled)
    return f"{', '.join(cancelled)} cancelled: {fixes}", cancelled
