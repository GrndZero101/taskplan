"""The `require_parent` rules: which open items lack a milestone, and when that is refused.

`require_parent` is `off`, `new` or `all`. It covers the kinds task, bug, chore and checkpoint,
never a milestone, and ignores closed items. A checkpoint that depends on a milestone is placed
by the milestone it gates (`sensitive.add_checkpoint_after` makes these), so it is never an
orphan, is never refused for lacking a parent, and may have its parent cleared. `orphans` finds the unparented open items;
`refuse_new_orphans` and `refuse_clearing_parent` guard what a command would create or leave
unparented under `new` and `all`; `refuse_unreconciled` is the guard on every mutation under
`all` while orphans remain; `parent_warnings` feeds `tp store check`, which never fails on them.
The Inbox, the open milestone tagged `inbox`, is where an orphan may be parked: `find_inbox`
picks the one in use (the lowest id) and `inbox.ensure_inbox` creates it when it is missing.
"""

from collections.abc import Mapping, Sequence
from typing import Literal

from .creating import NewTask
from .errors import ErrorCode, TpError
from .graph import Problem
from .models import CLOSED, Kind, Task, id_sort_key
from .parked import is_parked_milestone, open_parked_milestones

type ParentMode = Literal["off", "new", "all"]

INBOX_TAG = "inbox"
INBOX_TITLE = "Inbox"


def is_inbox(task: Task) -> bool:
    """Return True when `task` is a milestone tagged as the Inbox.

    Args:
        task: The task to test.

    Returns:
        Whether it is a milestone carrying the `inbox` tag.
    """
    return task.kind is Kind.milestone and INBOX_TAG in task.tags


def _id_key(task: Task) -> tuple[str, int]:
    """Return the sort key of `task`: its id, numerically."""
    return id_sort_key(task.id)


def _sorted(tasks: Sequence[Task]) -> list[Task]:
    """Return `tasks` in id order."""
    return sorted(tasks, key=_id_key)


def _open_inboxes(tasks: Mapping[str, Task]) -> list[Task]:
    """Return every open Inbox, lowest id first."""
    found = [task for task in tasks.values() if is_inbox(task) and task.status not in CLOSED]
    return _sorted(found)


def find_inbox(tasks: Mapping[str, Task]) -> Task | None:
    """Return the open Inbox with the lowest id, or None when there is none.

    Args:
        tasks: Every task, by id.

    Returns:
        The Inbox in use, or None.
    """
    inboxes = _open_inboxes(tasks)
    return inboxes[0] if inboxes else None


def _gates_milestone(task: Task, tasks: Mapping[str, Task]) -> bool:
    """Return True when `task` is a checkpoint that depends on a milestone in `tasks`."""
    if task.kind is not Kind.checkpoint:
        return False
    deps = [tasks[dep] for dep in task.depends_on if dep in tasks]
    return any(dep.kind is Kind.milestone for dep in deps)


def orphans(tasks: Mapping[str, Task]) -> list[Task]:
    """Return the open items, other than milestones, that have no parent, in id order.

    A checkpoint that depends on a milestone is placed by it and is not an orphan.

    Args:
        tasks: Every task, by id.

    Returns:
        The orphans.
    """
    found = [
        task
        for task in tasks.values()
        if task.kind is not Kind.milestone
        and task.status not in CLOSED
        and task.parent is None
        and not _gates_milestone(task, tasks)
    ]
    return _sorted(found)


def milestone_choices(tasks: Mapping[str, Task]) -> list[dict[str, str]]:
    """Return the id and title of every open milestone but the Parked one, in id order.

    Args:
        tasks: Every task, by id.

    Returns:
        One `{"id", "title"}` mapping per open milestone; parked work is not placed by choosing one.
    """
    milestones = [
        task
        for task in tasks.values()
        if task.kind is Kind.milestone
        and task.status not in CLOSED
        and not is_parked_milestone(task)
    ]
    return [{"id": task.id, "title": task.title} for task in _sorted(milestones)]


def orphan_refusal(titles: Sequence[str], tasks: Mapping[str, Task]) -> TpError:
    """Return the error for new items that would have no milestone.

    Args:
        titles: The titles of the items refused.
        tasks: Every task, by id, to list the open milestones from.

    Returns:
        An `E_VALIDATION` error naming the titles and the milestones to choose from.
    """
    named = ", ".join(f'"{title}"' for title in titles)
    return TpError(
        ErrorCode.E_VALIDATION,
        f"this project requires a milestone: {named}",
        details={"milestones": milestone_choices(tasks)},
        hint="pass --parent M-ID, or --inbox",
    )


def _item_gates_milestone(item: NewTask, tasks: Mapping[str, Task], batch_keys: set[str]) -> bool:
    """Return True when `item` is a checkpoint depending on an existing or same-batch milestone."""
    if item.kind is not Kind.checkpoint:
        return False
    for dep in item.depends_on:
        found = tasks.get(dep)
        if dep in batch_keys or (found is not None and found.kind is Kind.milestone):
            return True
    return False


def refuse_new_orphans(
    items: Sequence[NewTask], tasks: Mapping[str, Task], mode: ParentMode
) -> None:
    """Raise when `mode` is not off and an item to create would have no milestone.

    A milestone is exempt, and an item counts as parented when it names a parent, asks for the
    Inbox, or is added parked, which the Parked milestone places. A checkpoint that depends on a
    milestone, existing or the key of one in the same batch, is placed by it and exempt too.

    Args:
        items: The items about to be created.
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Raises:
        TpError: `E_VALIDATION`, listing the open milestones, when an item would be an orphan.
    """  # noqa: DOC501, DOC502 - ruff reads `raise orphan_refusal(...)` as a class; it raises TpError
    if mode == "off":
        return
    batch_keys = {item.key for item in items if item.kind is Kind.milestone and item.key}
    bare = [
        item.title
        for item in items
        if item.kind is not Kind.milestone
        and item.parent is None
        and not item.inbox
        and not item.park
        and not _item_gates_milestone(item, tasks, batch_keys)
    ]
    if bare:
        raise orphan_refusal(bare, tasks)


def refuse_clearing_parent(task: Task, tasks: Mapping[str, Task], mode: ParentMode) -> None:
    """Raise when `mode` is not off and clearing `task`'s parent would orphan an open item.

    A checkpoint that depends on a milestone may be cleared: that milestone places it.

    Args:
        task: The task whose parent is being cleared.
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Raises:
        TpError: `E_VALIDATION` when `task` is an open non-milestone.
    """
    if mode == "off" or task.kind is Kind.milestone or task.status in CLOSED:
        return
    if _gates_milestone(task, tasks):
        return
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"this project requires a milestone: {task.id} cannot be left without one",
        details={"milestones": milestone_choices(tasks)},
        hint="move it with --parent M-ID instead of clearing it",
    )


def unreconciled(tasks: Mapping[str, Task], mode: ParentMode) -> list[str]:
    """Return the ids of the orphans that hold the guard: every orphan under `all`, else none.

    Args:
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Returns:
        The orphans' ids in id order, or an empty list when `mode` is not `all`.
    """
    if mode != "all":
        return []
    return [task.id for task in orphans(tasks)]


def refuse_unreconciled(tasks: Mapping[str, Task], mode: ParentMode) -> None:
    """Raise under `all` while any open item has no milestone.

    Args:
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Raises:
        TpError: `E_UNRECONCILED`, naming the orphans, when `mode` is `all` and any remain.
    """
    ids = unreconciled(tasks, mode)
    if not ids:
        return
    raise TpError(
        ErrorCode.E_UNRECONCILED,
        f"{len(ids)} open item(s) have no milestone; reconcile the plan first",
        details={"orphans": ids},
        hint=(
            "run tp plan reconcile, then tp plan reconcile --apply FILE; "
            "the taskplan skill's reference/reconcile.md says how"
        ),
    )


def parent_warnings(tasks: Mapping[str, Task], mode: ParentMode) -> list[Problem]:
    """Return the `tp store check` warnings: orphans (unless `off`), extra Inboxes and Parked milestones.

    Args:
        tasks: Every task, by id.
        mode: The project's `require_parent`.

    Returns:
        The warnings; none of them fails the check.
    """
    found: list[Problem] = []
    if mode != "off":
        for task in orphans(tasks):
            message = f"{task.id} has no milestone; run tp plan reconcile"
            found.append(Problem("orphan", task.id, message))
    inboxes = _open_inboxes(tasks)
    for extra in inboxes[1:]:
        message = f"{extra.id} is a second Inbox; {inboxes[0].id} is the one in use"
        found.append(Problem("duplicate-inbox", extra.id, message))
    holding = open_parked_milestones(tasks)
    for extra in holding[1:]:
        message = f"{extra.id} is a second Parked milestone; {holding[0].id} is the one in use"
        found.append(Problem("duplicate-parked", extra.id, message))
    return found
