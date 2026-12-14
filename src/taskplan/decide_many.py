"""Settling several decisions in one `tp question decide` call, all or nothing.

The flow: `parse_decide_args` reads the command's positional arguments. The form `ID N [KEY]` is
the one-target call it always was; any other is a list of targets, `ID:N` or `ID:all`, then an
optional shared key (`_target` parses each). The command aims itself at the targets' one project
(`options.qualify_ids`), then `settle_targets` runs in one transaction: `_pairs` turns each target
into `(id, n)` pairs, `ID:all` into every decision on the item still waiting on the owner, and
each pair is settled in order by `settling.decide`, the same as a one-target call. A target that
fails raises with its own text in front (`_for_target`), so the transaction is abandoned and
nothing is written.

`all` is a word, not `*`, so it reaches tp unexpanded from a POSIX shell and from PowerShell.
"""

import dataclasses
from collections.abc import Sequence

from .decisions import DecisionState, is_decision, state_of
from .errors import ErrorCode, TpError
from .models import OPTION_KEYS
from .rework import Workshop
from .settling import Settle, Settled, decide
from .store import Transaction

EVERY = "all"
TARGET_HINT = "write ID:N or ID:all, e.g. tp question decide M-0014:1 T-0082:all --recommended"


@dataclasses.dataclass(frozen=True)
class Target:
    """One target as given, the item it names, and its decision number; None for every waiting."""

    text: str
    task_id: str
    number: int | None


@dataclasses.dataclass(frozen=True)
class DecideArgs:
    """The targets a `tp question decide` call names, the shared key if any, and its form."""

    targets: tuple[Target, ...]
    choice: str | None
    single: bool  # the one-target form `ID N [KEY]`, whose output stays as it was


def _usage(message: str, target: str | None = None) -> TpError:
    """Return an `E_USAGE` error about the targets, naming `target` when there is one."""
    details = {} if target is None else {"target": target}
    return TpError(ErrorCode.E_USAGE, message, details=details, hint=TARGET_HINT)


def _target(text: str) -> Target:
    """Return the target `text` names: `ID:N` or `ID:all`, the id perhaps project-qualified.

    Raises:
        TpError: `E_USAGE` naming `text` when it is neither.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _usage(...)` as a class; it raises TpError
    head, colon, tail = text.rpartition(":")
    if not colon or not head:
        message = f"target {text!r} has no decision number"
        raise _usage(message, text)
    if tail.lower() == EVERY:
        return Target(text, head, None)
    if tail.isdigit() and int(tail) >= 1:
        return Target(text, head, int(tail))
    message = f"target {text!r} ends in {tail!r}, not a number or {EVERY}"
    raise _usage(message, text)


def parse_decide_args(values: Sequence[str]) -> DecideArgs:
    """Return the targets and shared key of `tp question decide`'s positional arguments.

    Args:
        values: The arguments as given: `ID N [KEY]`, or targets `ID:N` and `ID:all`, then an
            optional option key that applies to every target.

    Returns:
        The targets, the key, and whether the call used the one-target form.

    Raises:
        TpError: `E_USAGE` when no target is given, or one is neither `ID:N` nor `ID:all`.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _usage(...)` as a class; it raises TpError
    args = list(values)
    if len(args) in {2, 3} and args[1].isdigit():
        choice = args[2] if len(args) == 3 else None  # noqa: PLR2004 - ID N KEY
        target = Target(f"{args[0]}:{args[1]}", args[0], int(args[1]))
        return DecideArgs((target,), choice, single=True)
    choice = args.pop() if len(args) > 1 and args[-1] in OPTION_KEYS else None
    if not args:
        message = "name at least one decision to settle"
        raise _usage(message)
    return DecideArgs(tuple(_target(text) for text in args), choice, single=False)


def _waiting(tx: Transaction, target: Target) -> list[int]:
    """Return the numbers of the decisions on `target`'s item still waiting on the owner.

    Raises:
        TpError: `E_USAGE` naming the target when none waits.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _usage(...)` as a class; it raises TpError
    task = tx.get(target.task_id)
    numbers: list[int] = []
    for question in task.questions:
        if is_decision(question) and state_of(question) is DecisionState.waiting:
            numbers.append(question.n)
    if not numbers:
        message = f"{target.text}: {task.id} has no decision waiting on you"
        raise _usage(message, target.text)
    return numbers


def _pairs(tx: Transaction, targets: Sequence[Target]) -> list[tuple[Target, int]]:
    """Return each target's decisions as `(target, n)`, in order, a decision named twice once."""
    pairs: list[tuple[Target, int]] = []
    seen: set[tuple[str, int]] = set()
    for target in targets:
        numbers = [target.number] if target.number is not None else _waiting(tx, target)
        for number in numbers:
            key = (target.task_id, number)
            if key in seen:
                continue
            seen.add(key)
            pairs.append((target, number))
    return pairs


def _for_target(error: TpError, target: Target) -> TpError:
    """Return `error` with the target it came from in front of its message and in its details."""
    details = {**error.details, "target": target.text}
    message = f"{target.text}: {error.message}; nothing was settled"
    return TpError(error.code, message, details=details, hint=error.hint)


def settle_targets(
    tx: Transaction, targets: Sequence[Target], how: Settle, workshop: Workshop
) -> list[Settled]:
    """Settle every decision `targets` name the way `how` says, in order, in one transaction.

    Args:
        tx: The open transaction; abandon it when this raises, so nothing is written.
        targets: The targets, their ids without a project prefix.
        how: The key, `--recommended` or `--agent`, and the note; its id and number are ignored.
        workshop: The project's id prefixes and docs, for a rework task.

    Returns:
        One outcome per decision settled, in order.

    Raises:
        TpError: The first target's failure, its text in front of the message.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _for_target(...)` as a class; it raises TpError
    settled: list[Settled] = []
    for target, number in _pairs(tx, targets):
        request = dataclasses.replace(how, task_id=target.task_id, number=number)
        try:
            settled.append(decide(tx, request, workshop))
        except TpError as error:
            raise _for_target(error, target) from error
    return settled
