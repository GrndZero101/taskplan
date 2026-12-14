"""Settling decisions: `tp question decide` and `tp question answer` (docs/spec-decisions.md).

`decide` checks it was given one of a key, `--recommended` or `--agent` (`_check_settle`), finds
the decision (`_decision`), and either hands it to the agent (`_delegated`) or builds its
resolution (`_resolution`, which asks a delegated decision's settler for a note) and the settled
question (`_settled`). `answer` does the same for `tp question answer`: a decision gets a custom
resolution, a free-text question goes to `questions.answer`. Both end in `_write`, which puts the
question back, notes it, unblocks an item that waited on the owner for nothing else
(`_unblocked`), and adds a rework task when the change overrides done work (`rework.py`).
"""

from dataclasses import dataclass

from .decisions import DecisionState, is_decision, option, state_of
from .errors import ErrorCode, TpError
from .models import Delegated, Note, Question, Resolution, Status, Task, Via
from .questions import answer as answer_question
from .questions import owner_pending
from .rework import Workshop, add_rework, needs_rework
from .store import Transaction


@dataclass(frozen=True)
class Settle:
    """What `tp question decide` was given: the decision, and one of a key, the recommendation or the agent."""

    task_id: str
    number: int
    choice: str | None = None
    recommended: bool = False
    agent: bool = False
    note: str | None = None


@dataclass(frozen=True)
class Settled:
    """What settling did: the item and question after, whether it was unblocked, and any rework."""

    task: Task
    question: Question
    unblocked: bool
    rework: Task | None = None


def _check_settle(request: Settle) -> None:
    """Raise `E_USAGE` unless exactly one of a key, `--recommended` and `--agent` was given.

    Raises:
        TpError: `E_USAGE` naming the three ways to settle.
    """
    given = [request.choice is not None, request.recommended, request.agent]
    if sum(given) == 1:
        return
    raise TpError(
        ErrorCode.E_USAGE,
        "give exactly one of an option key, --recommended or --agent",
        hint=f"tp question decide {request.task_id} {request.number} b",
    )


def _question(task: Task, number: int) -> Question:
    """Return question `number` of `task`.

    Raises:
        TpError: `E_NOT_FOUND` when the task has no such question.
    """
    if 1 <= number <= len(task.questions):
        return task.questions[number - 1]
    raise TpError(
        ErrorCode.E_NOT_FOUND,
        f"{task.id} has no question {number}",
        details={"id": task.id, "n": number, "questions": len(task.questions)},
        hint=f"list them with `tp question decisions` or `tp task show {task.id}`",
    )


def _decision(task: Task, number: int) -> Question:
    """Return decision `number` of `task`.

    Raises:
        TpError: `E_USAGE` when the question has no options; `E_NOT_FOUND` when there is none.
    """
    question = _question(task, number)
    if is_decision(question):
        return question
    raise TpError(
        ErrorCode.E_USAGE,
        f"{task.id} question {number} has no options, so there is nothing to decide",
        details={"id": task.id, "n": number},
        hint=f'answer it in words: tp question answer {task.id} {number} "..."',
    )


def _usage_for(question: Question, message: str, hint: str) -> TpError:
    """Return an `E_USAGE` error about `question`, with its keys in the details."""
    keys = [found.key for found in question.options]
    return TpError(ErrorCode.E_USAGE, message, details={"n": question.n, "keys": keys}, hint=hint)


def _resolution(tx: Transaction, question: Question, request: Settle) -> Resolution:
    """Return how `request` settles `question`: as recommended, by the owner, or by the agent.

    Raises:
        TpError: `E_USAGE` for no recommendation, an unknown key, or a delegated decision
            settled without a note.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _usage_for(...)` as a class; it raises TpError
    note = request.note.strip() if request.note else None
    if request.recommended:
        if question.recommended is None:
            msg = f"decision {question.n} has no recommendation; pick an option"
            raise _usage_for(question, msg, "tp question decide ID N KEY")
        return Resolution(
            ts=tx.now(), by=tx.actor, via=Via.recommended, choice=question.recommended, note=note
        )
    key = request.choice or ""
    if option(question, key) is None:
        msg = f"decision {question.n} has no option {key!r}"
        raise _usage_for(question, msg, "pick one of the keys listed")
    via = Via.owner
    if state_of(question) is DecisionState.delegated:
        if not note:
            msg = f"decision {question.n} was handed to the agent; say why with --note"
            raise _usage_for(question, msg, 'tp question decide ID N KEY --note "why"')
        via = Via.agent
    return Resolution(ts=tx.now(), by=tx.actor, via=via, choice=key, note=note)


def _settled(question: Question, resolution: Resolution, text: str) -> Question:
    """Return `question` settled by `resolution`, with `text` as its answer."""
    return question.model_copy(
        update={
            "resolution": resolution,
            "answer": text,
            "answered_at": resolution.ts,
            "answered_by": resolution.by,
        }
    )


def _answer_text(question: Question, key: str | None) -> str:
    """Return how a settled choice reads as an answer: `b: Yours first`."""
    chosen = option(question, key) if key else None
    return f"{chosen.key}: {chosen.label}" if chosen else ""


def _delegated(tx: Transaction, question: Question) -> Question:
    """Return `question` handed to the agent.

    Raises:
        TpError: `E_USAGE` when it is already settled.
    """
    if state_of(question) is DecisionState.settled:
        raise TpError(
            ErrorCode.E_USAGE,
            f"decision {question.n} is already settled; decide again with an option key",
            details={"n": question.n},
            hint="tp question decide ID N KEY",
        )
    return question.model_copy(update={"delegated": Delegated(ts=tx.now(), by=tx.actor)})


def _unblocked(task: Task) -> dict[str, object]:
    """Return the changes unblocking `task` when it waited on the owner for decisions now settled."""
    if task.status is not Status.blocked or not task.needs_decision or owner_pending(task):
        return {}
    return {"status": Status.todo, "blocked_reason": None, "needs_decision": False}


def _write(
    tx: Transaction, task: Task, question: Question, note: str, workshop: Workshop
) -> Settled:
    """Return what writing `question` back on `task`, with `note`, did.

    It unblocks an item that can go on, and adds a rework task when the change overrides work
    already done.
    """
    before = task.questions[question.n - 1]
    rework = None
    if needs_rework(task, before, question):
        rework = add_rework(tx, task, before, question, workshop)
        note = f"{note}; rework in {rework.id}"
    stamp = tx.now()
    questions = list(task.questions)
    questions[question.n - 1] = question
    with_question = task.updated({"questions": questions})
    unblock = _unblocked(with_question)
    changes: dict[str, object] = {
        **unblock,
        "notes": [*task.notes, Note(ts=stamp, text=note)],
        "updated_at": stamp,
    }
    updated = with_question.updated(changes)
    tx.replace(updated, "decide")
    return Settled(updated, question, unblocked=bool(unblock), rework=rework)


def decide(tx: Transaction, request: Settle, workshop: Workshop) -> Settled:
    """Settle a decision with an option or its recommendation, or hand it to the agent.

    Args:
        tx: The open transaction.
        request: The decision, and how it is settled.
        workshop: The project's id prefixes and docs, for a rework task.

    Returns:
        The item and decision after, whether the item was unblocked, and any rework task.

    Raises:
        TpError: `E_USAGE` for a bad request or a question with no options; `E_NOT_FOUND` for no
            such question.
    """  # noqa: DOC502 - raised by the helpers this calls
    _check_settle(request)
    task = tx.get(request.task_id)
    question = _decision(task, request.number)
    if request.agent:
        handed = _delegated(tx, question)
        return _write(tx, task, handed, f"decision {question.n} handed to the agent", workshop)
    resolution = _resolution(tx, question, request)
    text = _answer_text(question, resolution.choice)
    settled = _settled(question, resolution, text)
    note = f"decision {question.n} settled via {resolution.via}: {text}"
    if resolution.note:
        note = f"{note} ({resolution.note})"
    return _write(tx, task, settled, note, workshop)


def answer(tx: Transaction, task_id: str, number: int, text: str, workshop: Workshop) -> Settled:
    """Answer question `number` in words; on a decision, that is a custom answer.

    Args:
        tx: The open transaction.
        task_id: The item the question is on.
        number: The question's number, from 1.
        text: The answer.
        workshop: The project's id prefixes and docs, for a rework task.

    Returns:
        The item and question after, whether the item was unblocked, and any rework task.

    Raises:
        TpError: `E_USAGE` for an empty answer; `E_NOT_FOUND` for no such question.
    """
    task = tx.get(task_id)
    question = _question(task, number)
    if not is_decision(question):
        answered = answer_question(tx, task_id, number, text, tx.now)
        return Settled(tx.get(task_id), answered, unblocked=False)
    body = text.strip()
    if not body:
        raise TpError(
            ErrorCode.E_USAGE, "an answer cannot be empty", hint='tp question answer ID N "..."'
        )
    resolution = Resolution(ts=tx.now(), by=tx.actor, via=Via.custom)
    settled = _settled(question, resolution, body)
    return _write(tx, task, settled, f"decision {number} answered: {body}", workshop)
