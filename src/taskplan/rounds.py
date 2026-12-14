"""Fix rounds: how many times `tp task done` refused a task on its merits, and the block after too many.

A round is counted when `tp task done` is refused by a failing verify command (exit 2) or by a sign-off
that failed. A missing or stale sign-off, a usage error, or `tp task verify` counts nothing, so an agent
can iterate with `tp task verify` freely. `failed_round` returns the changes one more round makes: the
count, and with `max_rounds` set (0 is off) a move to blocked once the count reaches it, with the
reason `failed N rounds`. `tp task unblock` keeps the count, so the next failure blocks again at once;
`tp task unblock --reset-rounds`, a person's to run, and `tp task reopen` set it back to 0.
"""

from datetime import datetime
from typing import Any

from .models import Note, Status, Task


def blocked_reason(rounds: int) -> str:
    """Return the reason a task is blocked after `rounds` failed rounds.

    Args:
        rounds: The number of failed rounds.

    Returns:
        The reason text, `failed N rounds`.
    """
    return f"failed {rounds} rounds"


def failed_round(task: Task, max_rounds: int, stamp: datetime) -> dict[str, Any]:
    """Return the changes that count one more failed round on `task`, blocking it at the limit.

    Args:
        task: The task `tp task done` refused.
        max_rounds: The project's limit; 0 turns blocking off.
        stamp: The time recorded on `updated_at` and any note.

    Returns:
        The task's field changes: `rounds` and `updated_at`, plus a move to blocked with its
        reason and a note once `max_rounds` is reached.
    """
    rounds = task.rounds + 1
    changes: dict[str, Any] = {"rounds": rounds, "updated_at": stamp}
    if not max_rounds or rounds < max_rounds or task.status is Status.blocked:
        return changes
    reason = blocked_reason(rounds)
    changes["status"] = Status.blocked
    changes["blocked_reason"] = reason
    changes["notes"] = [*task.notes, Note(ts=stamp, text=f"blocked: {reason}")]
    return changes
