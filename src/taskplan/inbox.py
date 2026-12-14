"""Creating the holding milestones, the Inbox and the Parked milestone, on first use."""

from collections.abc import Callable
from datetime import datetime

from .creating import NewTask, add_task
from .docs import DocStore
from .models import Kind, Task, utc_now
from .parents import INBOX_TAG, INBOX_TITLE, find_inbox
from .parked import PARKED_TAG, PARKED_TITLE, find_parked
from .store import Transaction


def ensure_inbox(
    tx: Transaction,
    prefix: str,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> Task:
    """Return the open Inbox, creating it in `tx` when the project has none.

    Args:
        tx: The open transaction.
        prefix: The milestone id prefix, for a new Inbox.
        docs: The doc store, which `add_task` links through.
        now: The clock for a new Inbox's timestamps.

    Returns:
        The Inbox in use.
    """
    existing = find_inbox(tx.tasks)
    if existing is not None:
        return existing
    new = NewTask(title=INBOX_TITLE, kind=Kind.milestone, tags=[INBOX_TAG])
    return add_task(tx, new, tx.allocate_id(prefix), docs, now)


def ensure_parked(
    tx: Transaction,
    prefix: str,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> Task:
    """Return the open Parked milestone, creating it in `tx` when the project has none.

    Args:
        tx: The open transaction.
        prefix: The milestone id prefix, for a new Parked milestone.
        docs: The doc store, which `add_task` links through.
        now: The clock for a new Parked milestone's timestamps.

    Returns:
        The Parked milestone in use.
    """
    existing = find_parked(tx.tasks)
    if existing is not None:
        return existing
    new = NewTask(title=PARKED_TITLE, kind=Kind.milestone, tags=[PARKED_TAG])
    return add_task(tx, new, tx.allocate_id(prefix), docs, now)


def resolve_inbox(
    tx: Transaction, items: list[NewTask], prefix: str, docs: DocStore
) -> list[NewTask]:
    """Return `items` with the Inbox as parent where `inbox` was asked for.

    The Inbox is found or created once, and only when some item asks for it.

    Args:
        tx: The open transaction.
        items: The items about to be created.
        prefix: The milestone id prefix, for a new Inbox.
        docs: The doc store, which `ensure_inbox` links through.

    Returns:
        The items, those that asked for the Inbox now parented under it.
    """
    if not any(item.inbox for item in items):
        return items
    inbox = ensure_inbox(tx, prefix, docs)
    changes = {"parent": inbox.id, "inbox": False}
    return [item.model_copy(update=changes) if item.inbox else item for item in items]
