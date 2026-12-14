"""Which task `tp task next` would print: for `tp task next` itself, and for `tp task done` and `tp task approve`.

`pick_next` loads the tasks, refuses an unreconciled plan as `tp task next` does, and returns the first
ready task with the tasks and waits it was picked from. When it found none, `nothing_ready` builds
the exit-3 error `tp task next` raises, its details from `waiting_details`.

`tp task done` and `tp task approve` call `next_up` once they have closed their task. It calls `pick_next`
and never raises: a refusal becomes `waiting.refused`, so naming the next task cannot fail a
close. Its `NextUp` gives the members the acknowledgement adds (`extras`) and the line a person
reads (`line`).
"""

import dataclasses
from typing import TypedDict

from ..errors import ErrorCode, TpError
from ..models import Task
from ..parents import ParentMode, refuse_unreconciled
from ..queries import next_task, summarize
from ..store import Store
from ..waits import WaitReader, WaitState, describe_waiting, unsatisfied


@dataclasses.dataclass(frozen=True)
class Pick:
    """The task `tp task next` would print, or None, and the tasks and waits it was picked from."""

    task: Task | None
    context: dict[str, Task]
    held: dict[str, list[WaitState]]
    reader: WaitReader


@dataclasses.dataclass(frozen=True)
class NextUp:
    """What `tp task done` and `tp task approve` say comes next: a task, or what waits instead."""

    task: Task | None
    waiting: dict[str, object] = dataclasses.field(default_factory=dict)

    def extras(self) -> dict[str, object]:
        """Return the members the acknowledgement adds.

        Returns:
            `next` as the task's `id` and `title`; or `next` null and `waiting`.
        """
        if self.task is not None:
            return {"next": {"id": self.task.id, "title": self.task.title}}
        return {"next": None, "waiting": self.waiting}

    def line(self) -> str | None:
        """Return the line naming the next task for a person, or None when there is none.

        Returns:
            `next: ID TITLE`, or None.
        """
        if self.task is None:
            return None
        return f"next: {self.task.id} {self.task.title}"


def pick_next(
    store: Store, mode: ParentMode, parent: str | None = None, reader: WaitReader | None = None
) -> Pick:
    """Return the task `tp task next` would print, refusing an unreconciled plan as it does.

    Args:
        store: The store to read.
        mode: The project's `require_parent`.
        parent: A milestone to pick under, or None for any.
        reader: Resolves waits on other projects; a fresh one by default.

    Returns:
        The first ready task, or None, with the tasks and waits it came from.

    Raises:
        TpError: `E_UNRECONCILED` when `mode` is `all` and an open item has no milestone.
    """  # noqa: DOC502 - raised by `refuse_unreconciled`, which this calls
    context = {task.id: task for task in store.load_tasks()}
    refuse_unreconciled(context, mode)
    wait_reader = reader if reader is not None else WaitReader()
    held = unsatisfied(context.values(), wait_reader)
    task = next_task(context, parent, held)
    return Pick(task=task, context=context, held=held, reader=wait_reader)


class WaitingDetails(TypedDict):
    """What holds the work when nothing is ready: the details of `tp task next`'s exit 3."""

    doing: list[str]
    blocked: list[str]
    awaiting_approval: list[str]
    needs_decision: list[str]
    human_owned: list[str]
    waiting_on_projects: dict[str, list[str]]


def waiting_details(pick: Pick) -> WaitingDetails:
    """Return what holds the work when nothing is ready, as `tp task next` gives it with exit 3.

    Args:
        pick: A pick that found no task.

    Returns:
        The ids doing, blocked, awaiting approval, needing a decision, owned by a person, and
        waiting on other projects; each list possibly empty.
    """
    summary = summarize(pick.context, waiting=describe_waiting(pick.held))
    return WaitingDetails(
        doing=summary.doing,
        blocked=[item.id for item in summary.blocked],
        awaiting_approval=summary.awaiting_approval,
        needs_decision=summary.needs_decision,
        human_owned=summary.human_owned,
        waiting_on_projects=summary.waiting_on_projects,
    )


def _empty_hint(awaiting: list[str], deciding: list[str]) -> str:
    """Return what to do when nothing is ready: wait for a person, or unblock and add work."""
    if awaiting:
        return f"waiting for a person to approve {', '.join(awaiting)} with `tp task approve`"
    if deciding:
        return f"waiting for the owner to answer the questions on {', '.join(deciding)}"
    return "finish the doing task, unblock a blocked one, or add tasks"


def nothing_ready(pick: Pick) -> TpError:
    """Return the error `tp task next` raises when no task is ready.

    Args:
        pick: A pick that found no task.

    Returns:
        An `E_EMPTY` error (exit 3) whose details say what holds the work.
    """
    details = waiting_details(pick)
    hint = _empty_hint(details["awaiting_approval"], details["needs_decision"])
    return TpError(ErrorCode.E_EMPTY, "no ready task", details=dict(details), hint=hint)


def next_up(store: Store, mode: ParentMode) -> NextUp:
    """Return the task `tp task next` would print now, or what waits instead; never raise.

    Args:
        store: The store to read, after the close.
        mode: The project's `require_parent`.

    Returns:
        The next task; or none, with `waiting` holding the non-empty members of `tp task next`'s
        exit-3 details, or `refused`, the error `tp task next` would refuse with.
    """
    try:
        pick = pick_next(store, mode)
    except TpError as exc:
        return NextUp(task=None, waiting={"refused": exc.to_json()})
    if pick.task is not None:
        return NextUp(task=pick.task)
    waiting: dict[str, object] = {}
    for name, ids in waiting_details(pick).items():
        if ids:
            waiting[name] = ids
    return NextUp(task=None, waiting=waiting)
