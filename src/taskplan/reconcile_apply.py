"""Applying a `tp plan reconcile` moves file: new milestones, then every move, in one transaction.

The flow: `read_moves_file` parses the YAML or JSON file into a `MovesFile`; `apply_moves` runs
inside one open store transaction. It refuses an empty file, collects every problem with the
moves (`_problems`, which uses `_target_problem` per move) and raises them all at once, creates
the new milestones with `add_tasks` and maps their keys to ids, finds or creates the Inbox when a
move asks for it (`_resolve_targets`), then files each item under its milestone with a note
(`_move_one`). A move to `parked` parks the item instead (`_park_all`, through `parking.park`),
once `_park_problem` has made sure every open task depending on it is parked in the same file.
Nothing is written when any step raises, as the transaction is then abandoned.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from .creating import NewTask, Prefixes, add_tasks, check_parent
from .docs import DocStore
from .errors import ErrorCode, TpError
from .inbox import ensure_inbox
from .models import CLOSED, PARKABLE, Kind, Note, Task, id_sort_key, utc_now
from .parents import orphans
from .parked import is_parked, is_parked_milestone, unparked_dependents
from .parking import Holding, ParkRequest, park
from .store import Transaction

INBOX_TARGET = "inbox"
PARKED_TARGET = "parked"
PARKED_REASON = "parked during reconcile"
RESERVED = frozenset({INBOX_TARGET, PARKED_TARGET})


class MovesFile(BaseModel):
    """The moves file: new milestones to create, and which milestone each item moves under."""

    model_config = ConfigDict(extra="forbid")

    milestones: list[NewTask] = []
    moves: dict[str, str] = {}


@dataclass(frozen=True)
class Move:
    """One item filed under a milestone."""

    id: str
    milestone: str


@dataclass(frozen=True)
class Applied:
    """What `apply_moves` did: the milestones created, the moves made, the orphans left."""

    created: list[Task]
    moves: list[Move]
    remaining: list[str]


def read_moves_file(path: Path) -> MovesFile:
    """Read and validate a moves file, YAML or JSON.

    Args:
        path: The file to read.

    Returns:
        The validated moves.

    Raises:
        TpError: `E_USAGE` when the file cannot be read or is not a valid moves file.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return MovesFile.model_validate({} if raw is None else raw)
    except (OSError, yaml.YAMLError, ValidationError) as e:
        msg = f"cannot use moves file {path}: {e}"
        raise TpError(
            ErrorCode.E_USAGE, msg, hint="write milestones: [...] and moves: {T-ID: M-ID}"
        ) from e


def _target_problem(move_id: str, target: str, tx: Transaction, keys: set[str]) -> str | None:
    """Return what is wrong with `target`, or None for a key, inbox, parked or an open milestone."""
    if target in keys or target in RESERVED:
        return None
    found = tx.tasks.get(target)
    if found is not None and is_parked_milestone(found):
        return f"{move_id}: target {target} is the Parked milestone; move it to parked instead"
    if found is not None and found.kind is Kind.milestone and found.status not in CLOSED:
        return None
    return (
        f"{move_id}: target {target} is not an open milestone, a key in this file, inbox or parked"
    )


def _id_problem(move_id: str, tx: Transaction) -> str | None:
    """Return what is wrong with moving `move_id`, or None when it is an open task or checkpoint."""
    item = tx.tasks.get(move_id)
    if item is None:
        return f"{move_id}: no such task"
    if item.kind is Kind.milestone:
        return f"{move_id}: is a milestone; only tasks and checkpoints move"
    if item.status in CLOSED:
        return f"{move_id}: is {item.status}; only open items move"
    return None


def _key_problem(key: str, tx: Transaction) -> str | None:
    """Return why a new milestone's `key` would shadow a real target, or None when it is free."""
    if key in RESERVED:
        return f'key "{key}" is reserved as a target; pick another'
    if key in tx.tasks:
        return f'key "{key}" is an existing id; pick another'
    return None


def _park_problem(move_id: str, tx: Transaction, parking: set[str]) -> str | None:
    """Return why `move_id` cannot be parked with the others in `parking`, or None when it can."""
    item = tx.tasks.get(move_id)
    if item is None or item.kind is Kind.milestone or item.status in CLOSED:
        return None
    if item.kind not in PARKABLE:
        return f"{move_id}: is a {item.kind}; only a task, bug or chore can be parked"
    left = [dep for dep in unparked_dependents(move_id, tx.tasks) if dep not in parking]
    if left:
        return f"{move_id}: {', '.join(left)} depend(s) on it; park them too, or remap them"
    return None


def _problems(tx: Transaction, moves: MovesFile) -> list[str]:
    """Return one string per problem in the moves, in file order."""
    keys = {new.key for new in moves.milestones if new.key is not None}
    found = [problem for key in sorted(keys) if (problem := _key_problem(key, tx)) is not None]
    parking = {move_id for move_id, target in moves.moves.items() if target == PARKED_TARGET}
    for move_id, target in moves.moves.items():
        checks = [_id_problem(move_id, tx), _target_problem(move_id, target, tx, keys)]
        if move_id in parking:
            checks.append(_park_problem(move_id, tx, parking))
        found.extend(problem for problem in checks if problem is not None)
    return found


def _resolve_targets(
    tx: Transaction, moves: MovesFile, created: list[Task], prefix: str, docs: DocStore
) -> list[Move]:
    """Return the moves with each key and `inbox` replaced by a real milestone id."""
    ids = {
        new.key: task.id
        for new, task in zip(moves.milestones, created, strict=True)
        if new.key is not None
    }
    if INBOX_TARGET in moves.moves.values() and INBOX_TARGET not in ids:
        ids[INBOX_TARGET] = ensure_inbox(tx, prefix, docs).id
    return [
        Move(move_id, ids.get(target, target))
        for move_id, target in moves.moves.items()
        if target != PARKED_TARGET
    ]


def _park_all(tx: Transaction, moves: MovesFile, prefix: str, docs: DocStore) -> list[Move]:
    """Return the moves to `parked`, made: each item parked with every dependent, in id order."""
    parking = sorted(
        (move_id for move_id, target in moves.moves.items() if target == PARKED_TARGET),
        key=id_sort_key,
    )
    holding = Holding(prefix, docs)
    for move_id in parking:
        if not is_parked(tx.get(move_id)):
            request = ParkRequest(move_id, PARKED_REASON, with_dependents=True)
            park(tx, request, holding)
    return [Move(move_id, tx.get(move_id).parent or "") for move_id in parking]


def _move_one(tx: Transaction, move: Move, stamp: datetime) -> None:
    """File one item under its milestone, with a note, and write it."""
    item = tx.get(move.id)
    note = Note(ts=stamp, text=f"moved to {move.milestone} by reconcile")
    updated = item.updated({
        "parent": move.milestone,
        "notes": [*item.notes, note],
        "updated_at": stamp,
    })
    check_parent(updated, tx)
    tx.replace(updated, "edit")


def apply_moves(
    tx: Transaction,
    moves: MovesFile,
    prefixes: Prefixes,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> Applied:
    """Create the new milestones and file every item, all in `tx`.

    Args:
        tx: The open transaction; abandon it when this raises.
        moves: The validated moves file.
        prefixes: The id prefixes for each kind.
        docs: The doc store, which the new milestones link through.
        now: The clock for timestamps and notes.

    Returns:
        The milestones created, the moves made and the ids of the orphans still left.

    Raises:
        TpError: `E_USAGE` for an empty file, `E_VALIDATION` listing every bad move.
    """
    if not moves.milestones and not moves.moves:
        raise TpError(
            ErrorCode.E_USAGE, "nothing to apply: the moves file has no milestones and no moves"
        )
    problems = _problems(tx, moves)
    if problems:
        raise TpError(
            ErrorCode.E_VALIDATION,
            f"{len(problems)} problem(s) in the moves file",
            details={"errors": problems},
            hint="fix the lines listed and run tp plan reconcile --apply again; nothing was changed",
        )
    new = [item.model_copy(update={"kind": Kind.milestone}) for item in moves.milestones]
    created = add_tasks(tx, new, prefixes, docs, now)
    made = _resolve_targets(tx, moves, created, prefixes.milestone, docs)
    stamp = now()
    for move in made:
        _move_one(tx, move, stamp)
    parked = _park_all(tx, moves, prefixes.milestone, docs)
    return Applied(created, [*made, *parked], [task.id for task in orphans(tx.tasks)])
