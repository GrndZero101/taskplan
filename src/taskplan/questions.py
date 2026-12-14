"""Questions an agent records instead of asking, and blocking a task on a decision.

In an unattended run an agent never asks the owner anything mid-run: it proceeds on its own
recommendation and records the question with `tp question ask` (`ask`), which leaves the status alone, so
the question waits for the next stop. The owner's answer is recorded with `tp question answer` (`answer`).

When the agent cannot proceed without the answer, `tp task block ID --needs-decision` blocks the task and
sets `needs_decision` (`lifecycle.block`, which checks `open_questions` first: a decision needs a
question). Such a task cannot be unblocked while a question on it is open (`check_unblock`,
`E_OPEN_QUESTIONS`); unblocking clears the flag. `needs_decision` is a rule held in data, so it
registers the store feature `needs-decision` (`features.py`): a `tp` that predates it refuses to
write to the store, rather than unblocking the task past its questions.
"""

from collections.abc import Callable
from datetime import datetime

from .decisions import DecisionFields
from .errors import ErrorCode, TpError
from .models import Question, Task, utc_now
from .store import Transaction


def open_questions(task: Task) -> list[Question]:
    """Return the questions on `task` that have no answer yet.

    Args:
        task: The task to read.

    Returns:
        The unanswered questions, in order.
    """
    return [question for question in task.questions if question.answer is None]


def ask(
    tx: Transaction,
    task_id: str,
    text: str,
    now: Callable[[], datetime] = utc_now,
    decision: DecisionFields | None = None,
) -> Question:
    """Record a question on a task, numbered from 1 per task; the status is left alone.

    Args:
        tx: The open transaction to write through.
        task_id: The task to ask on.
        text: The question; surrounding whitespace is dropped.
        now: The clock; replaced in tests.
        decision: A decision's options, recommendation, mode and context; None for free text.

    Returns:
        The new question.

    Raises:
        TpError: `E_USAGE` when the question is empty.
    """
    body = text.strip()
    if not body:
        raise TpError(
            ErrorCode.E_USAGE,
            "a question cannot be empty",
            hint='tp question ask ID "Which rounding?"',
        )
    task = tx.get(task_id)
    stamp = now()
    fields = decision or DecisionFields()
    question = Question(
        n=len(task.questions) + 1,
        ts=stamp,
        actor=tx.actor,
        text=body,
        context=fields.context,
        options=list(fields.options),
        recommended=fields.recommended,
        mode=fields.mode,
    )
    updated = task.updated({"questions": [*task.questions, question], "updated_at": stamp})
    tx.replace(updated, "ask")
    return question


def answer(
    tx: Transaction,
    task_id: str,
    number: int,
    text: str,
    now: Callable[[], datetime] = utc_now,
) -> Question:
    """Record the answer to question `number` of a task; a later answer replaces an earlier one.

    Args:
        tx: The open transaction to write through.
        task_id: The task the question is on.
        number: The question's number, from 1.
        text: The answer; surrounding whitespace is dropped.
        now: The clock; replaced in tests.

    Returns:
        The question, now answered.

    Raises:
        TpError: `E_USAGE` when the answer is empty; `E_NOT_FOUND` when the task has no such
            question.
    """
    body = text.strip()
    if not body:
        raise TpError(
            ErrorCode.E_USAGE, "an answer cannot be empty", hint='tp question answer ID N "half up"'
        )
    task = tx.get(task_id)
    if not 1 <= number <= len(task.questions):
        raise TpError(
            ErrorCode.E_NOT_FOUND,
            f"{task.id} has no question {number}",
            details={"id": task.id, "n": number, "questions": len(task.questions)},
            hint=f"list them with `tp question list` or `tp task show {task.id}`",
        )
    stamp = now()
    answered = task.questions[number - 1].model_copy(
        update={"answer": body, "answered_at": stamp, "answered_by": tx.actor}
    )
    questions = list(task.questions)
    questions[number - 1] = answered
    tx.replace(task.updated({"questions": questions, "updated_at": stamp}), "answer")
    return answered


def owner_pending(task: Task) -> list[Question]:
    """Return the open questions on `task` that wait on the owner: all but delegated decisions.

    Args:
        task: The task to read.

    Returns:
        The unanswered questions not handed to the agent, in order.
    """
    return [question for question in open_questions(task) if question.delegated is None]


def check_needs_decision(task: Task) -> None:
    """Raise unless `task` has an open question a decision would answer.

    Args:
        task: The task to check.

    Raises:
        TpError: `E_USAGE` when the task has no open question.
    """
    if open_questions(task):
        return
    raise TpError(
        ErrorCode.E_USAGE,
        f"{task.id} has no open question, so there is no decision to wait for",
        details={"id": task.id},
        hint=f'record the question first: tp question ask {task.id} "what must be decided"',
    )


def check_unblock(task: Task) -> None:
    """Raise `E_OPEN_QUESTIONS` when `task` waits on a decision whose questions wait on the owner.

    Args:
        task: The task to check.

    Raises:
        TpError: `E_OPEN_QUESTIONS` when the task needs a decision and has open questions.
    """
    pending = owner_pending(task)
    if not task.needs_decision or not pending:
        return
    listed = [{"n": question.n, "text": question.text} for question in pending]
    raise TpError(
        ErrorCode.E_OPEN_QUESTIONS,
        f"{task.id} waits on a decision; {len(pending)} question(s) are open",
        details={"id": task.id, "questions": listed},
        hint=f'answer each first: tp question answer {task.id} N "the decision"',
    )
