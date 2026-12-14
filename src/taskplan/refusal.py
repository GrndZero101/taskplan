"""The `E_DEPS_NOT_DONE` refusal of `tp task start`, `tp task done` and `tp task approve`, with its frontier.

`deps_refusal` builds the one error both refusal sites raise (`lifecycle.check_start` and
`gate._check_ready_to_close`). Its message names the direct pending dependencies; its hint leads
with piece 2's fix for a cancelled one (`replacing.refusal_hint`), then names the frontier the
chain waits on (`taskstate.frontier`), then the site's default advice. Which tasks wait on another
project is resolved through `reader`, only here, on the error path, so a command that succeeds
reads no other project for it.
"""

import dataclasses
from collections.abc import Mapping

from .errors import ErrorCode, TpError
from .models import Task
from .replacing import refusal_hint
from .taskstate import Frontier, frontier, frontier_text
from .waits import WaitReader, held_entries, unsatisfied


def _held_entries(tasks: Mapping[str, Task], reader: WaitReader | None) -> dict[str, list[str]]:
    """Return each task waiting on another project, with the qualified ids it waits on."""
    if reader is None:
        return {}
    return held_entries(unsatisfied(tasks.values(), reader))


def _frontier_hint(chain: list[str], found: Frontier, held: Mapping[str, list[str]]) -> str:
    """Return what the chain waits on; the frontier alone when it is the chain itself."""
    if found.is_empty():
        return ""
    text = frontier_text(found, held)
    named = {*found.yours, *found.agent, *found.blocked, *found.stuck, *found.held}
    if named == set(chain):
        return f"next: {text}"
    verb = "waits" if len(chain) == 1 else "wait"
    return f"{', '.join(chain)} {verb} on {text}"


def deps_refusal(  # ruff: ignore[too-many-parameters]
    task: Task,
    pending: list[str],
    tasks: Mapping[str, Task],
    default: str,
    *,
    reader: WaitReader | None = None,
    cancelled_default: str | None = None,
    held: Mapping[str, list[str]] | None = None,
) -> TpError:
    """Return the refusal of `task` over its `pending` dependencies.

    `default` closes the hint; when a pending dependency is cancelled, `cancelled_default` does
    instead (nothing when None), after the fix for it.

    Args:
        task: The task being refused.
        pending: The ids of the dependencies that are still open.
        tasks: Every task, by id.
        default: The hint that closes the refusal.
        reader: The reader of cross-project waits, or None to read none.
        cancelled_default: The closing hint when a dependency is cancelled; None for none.
        held: The qualified ids each task waits on, used instead of reading through `reader`.

    Returns:
        The refusal error, with its fix as the hint.
    """
    cancel_hint, cancelled = refusal_hint(task, pending, tasks, "")
    if held is None:
        held = _held_entries(tasks, reader)
    chain = [dep_id for dep_id in pending if dep_id not in cancelled]
    found = frontier(chain, tasks, held)
    tail = cancelled_default if cancelled else default
    parts = [cancel_hint, _frontier_hint(chain, found, held), tail or ""]
    details: dict[str, object] = {"id": task.id, "pending": pending}
    if cancelled:
        details["cancelled"] = cancelled
    details["frontier"] = dataclasses.asdict(found)
    return TpError(
        ErrorCode.E_DEPS_NOT_DONE,
        f"{task.id} depends on unfinished {', '.join(pending)}",
        details=details,
        hint="; ".join(part for part in parts if part),
    )


def children_refusal(task: Task, children: list[str]) -> TpError:
    """Return the `E_CHILDREN_OPEN` refusal of a milestone whose children are not all closed.

    Args:
        task: The milestone being refused.
        children: The ids of its open children.

    Returns:
        The refusal error.
    """
    return TpError(
        ErrorCode.E_CHILDREN_OPEN,
        f"milestone {task.id} has open children: {', '.join(children)}",
        details={"id": task.id, "open": children},
        hint="finish or cancel each child first",
    )
