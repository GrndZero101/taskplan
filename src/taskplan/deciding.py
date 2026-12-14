"""Recording a decision with `tp question ask` (docs/spec-decisions.md).

`record_decision` checks the request (`_check_request`: two or three options, a recommendation
that names one, required unless blocking), turns each `label: cost` text into an `Option`
(`parse_option`), and records the question through `questions.ask`. A blocking decision then
blocks its item with `needs_decision` through `lifecycle.block`, in the same transaction, so a
refused block writes nothing. Settling one is `settling.py`.
"""

from dataclasses import dataclass, field

from .decisions import DecisionFields
from .errors import ErrorCode, TpError
from .lifecycle import block
from .models import MIN_OPTIONS, OPTION_KEYS, DecisionMode, Option, Question
from .questions import ask
from .store import Transaction

ASK_HINT = (
    'tp question ask ID "Which first?" --option "Stuck first: built" --option "Yours first: re-order" '
    "--recommend a"
)


@dataclass(frozen=True)
class DecisionRequest:
    """What `tp question ask` was given: the question, and a decision's parts when it has options."""

    text: str
    options: tuple[str, ...] = field(default=())
    recommended: str | None = None
    context: str | None = None
    blocking: bool = False


def _usage(message: str) -> TpError:
    """Return an `E_USAGE` error for a bad decision, with the example as its hint."""
    return TpError(ErrorCode.E_USAGE, message, hint=ASK_HINT)


def parse_option(text: str, key: str) -> Option:
    """Return the option keyed `key` from `label: cost`; the cost is optional.

    Args:
        text: The option as given, `label` or `label: cost`.
        key: Its key, `a` to `c`.

    Returns:
        The option.

    Raises:
        TpError: `E_USAGE` when the label is empty.
    """
    label, _, cost = text.partition(": ")
    if not label.strip():
        msg = f"option {key} has no label: {text!r}"
        raise TpError(ErrorCode.E_USAGE, msg, hint=ASK_HINT)
    return Option(key=key, label=label.strip(), cost=cost.strip() or None)


def _check_request(request: DecisionRequest) -> None:
    """Raise `E_USAGE` for decision parts without options, or options that cannot make one.

    Raises:
        TpError: `E_USAGE` naming what is wrong.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _usage(...)` as a class; it raises TpError
    count = len(request.options)
    if not count:
        if request.recommended or request.context or request.blocking:
            msg = "--recommend, --context and --blocking need options; add --option twice or more"
            raise _usage(msg)
        return
    if not MIN_OPTIONS <= count <= len(OPTION_KEYS):
        msg = f"a decision has {MIN_OPTIONS} to {len(OPTION_KEYS)} options, not {count}"
        raise _usage(msg)
    keys = OPTION_KEYS[:count]
    if request.recommended is not None and request.recommended not in keys:
        msg = f"--recommend {request.recommended} names no option; pick one of {', '.join(keys)}"
        raise _usage(msg)
    if request.recommended is None and not request.blocking:
        msg = "a provisional decision needs --recommend, the option the work goes ahead with"
        raise _usage(msg)


def _fields(request: DecisionRequest) -> DecisionFields:
    """Return the decision fields of `request`; none for a free-text question."""
    if not request.options:
        return DecisionFields()
    options = tuple(
        parse_option(text, key) for key, text in zip(OPTION_KEYS, request.options, strict=False)
    )
    mode = DecisionMode.blocking if request.blocking else DecisionMode.provisional
    context = request.context.strip() if request.context else None
    return DecisionFields(options, request.recommended, mode, context or None)


def record_decision(tx: Transaction, task_id: str, request: DecisionRequest) -> Question:
    """Record a question, or a decision, on an item; a blocking one also blocks it.

    Args:
        tx: The open transaction; abandon it when this raises.
        task_id: The item to ask on.
        request: The question and, for a decision, its options, recommendation, context and mode.

    Returns:
        The new question.

    Raises:
        TpError: `E_USAGE` for a bad decision; a blocking one raises as `tp task block` would.
    """  # noqa: DOC502 - raised by _check_request, questions.ask and lifecycle.block
    _check_request(request)
    question = ask(tx, task_id, request.text, tx.now, _fields(request))
    if request.blocking:
        reason = f"waits on decision {question.n}: {question.text}"
        block(tx, task_id, reason, tx.now, needs_decision=True)
    return question
