"""Scope growth: how many tasks a focused milestone had when it was focused, and has gained since.

`scope_of` finds the latest `focus` event for the milestone in `events.jsonl`, then replays every
event up to and including it, keeping each target's last known `parent` and `status` (`_replay`).
From that picture: `at_focus` counts the milestone's children then, cancelled ones left out; and
`added_since` counts today's children (not cancelled) that were not its children then. A store
whose events hold no `focus` event for the milestone gives an unknown scope, since this is a
display, not a check. For the same reason `scope_events` reads the log only when a milestone is
focused, and an unreadable log gives no events (so `scope unknown`) rather than an error.
"""

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from loguru import logger

from .errors import TpError
from .models import Event, Status, Task

FOCUS_ACTION = "focus"


@dataclasses.dataclass(frozen=True)
class Scope:
    """A focused milestone's size at focus and growth since; all None when unknown."""

    focused_at: datetime | None
    at_focus: int | None
    added_since: int | None


@dataclasses.dataclass
class _Seen:
    """What the events up to a moment say about one task."""

    parent: str | None = None
    status: str | None = None


def _focus_index(milestone_id: str, events: Sequence[Event]) -> int | None:
    """Return the position of the latest `focus` event for the milestone, or None."""
    found = None
    for index, event in enumerate(events):
        if event.action == FOCUS_ACTION and event.target == milestone_id:
            found = index
    return found


def _replay(events: Sequence[Event]) -> dict[str, _Seen]:
    """Return each target's last `parent` and `status`, as the given events leave them."""
    seen: dict[str, _Seen] = {}
    for event in events:
        after = event.after or {}
        item = seen.setdefault(event.target, _Seen())
        if "parent" in after:
            item.parent = after["parent"]
        if "status" in after:
            item.status = after["status"]
    return seen


def scope_of(milestone_id: str, tasks: Mapping[str, Task], events: Sequence[Event]) -> Scope:
    """Return the scope of a focused milestone, reconstructed from `events`.

    Args:
        milestone_id: The focused milestone's id.
        tasks: Every task in the store, by id.
        events: The event log, oldest first.

    Returns:
        When the milestone was last focused, its children then, and those added since; all None
        when the log holds no focus event for it.
    """
    index = _focus_index(milestone_id, events)
    if index is None:
        return Scope(None, None, None)
    then = _replay(events[: index + 1])
    at_focus = 0
    for item in then.values():
        if item.parent == milestone_id and item.status != str(Status.cancelled):
            at_focus += 1
    added = 0
    for task in tasks.values():
        if task.parent != milestone_id or task.status is Status.cancelled:
            continue
        before = then.get(task.id)
        if before is None or before.parent != milestone_id:
            added += 1
    return Scope(events[index].ts, at_focus, added)


def scope_events(tasks: Mapping[str, Task], load: Callable[[], list[Event]]) -> list[Event]:
    """Return the events scope needs: none when nothing is focused or the log cannot be read.

    Args:
        tasks: Every task in the store, by id.
        load: Reads the event log; only called when some task is focused.

    Returns:
        The events, or an empty list when nothing is focused or the log cannot be read.
    """
    if not any(task.focus for task in tasks.values()):
        return []
    try:
        return load()
    except TpError as exc:
        logger.warning("cannot read the event log, so scope is unknown: {}", exc.message)
        return []
