"""What a decision is, read from a question alone (docs/spec-decisions.md).

A question with options is a decision. `state_of` reads where one stands: `waiting` on the owner,
`delegated` to the agent, or `settled`. `in_force` is the choice the work follows: the resolution's,
or, for an unsettled provisional decision, the recommendation. Recording and settling them is in
`deciding.py`; the `decisions` store feature registers while any question has options.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .errors import ErrorCode, TpError
from .models import DecisionMode, Option, Question, Task


@dataclass(frozen=True)
class DecisionFields:
    """What makes a new question a decision; the defaults are a free-text question."""

    options: tuple[Option, ...] = field(default=())
    recommended: str | None = None
    mode: DecisionMode | None = None
    context: str | None = None


class DecisionState(StrEnum):
    """Where a decision stands."""

    waiting = "waiting"
    delegated = "delegated"
    settled = "settled"


def is_decision(question: Question) -> bool:
    """Return True when `question` is a decision: it has options.

    Args:
        question: The question to test.

    Returns:
        Whether it carries options.
    """
    return bool(question.options)


def state_of(question: Question) -> DecisionState:
    """Return where a decision stands.

    Args:
        question: A decision.

    Returns:
        `settled` once answered, `delegated` once handed to the agent, else `waiting`.
    """
    if question.answer is not None:
        return DecisionState.settled
    if question.delegated is not None:
        return DecisionState.delegated
    return DecisionState.waiting


def waits_on_owner(question: Question) -> bool:
    """Return True for a decision still waiting on the owner.

    Args:
        question: The question to test.

    Returns:
        Whether it is a decision in state `waiting`.
    """
    return is_decision(question) and state_of(question) is DecisionState.waiting


def in_force(question: Question) -> str | None:
    """Return the option key the work follows, or None when it follows none.

    Args:
        question: A decision.

    Returns:
        The resolution's choice once settled (None for a custom answer); for an unsettled
        provisional decision, the recommendation; otherwise None.
    """
    if question.resolution is not None:
        return question.resolution.choice
    if question.mode is DecisionMode.provisional:
        return question.recommended
    return None


def option(question: Question, key: str) -> Option | None:
    """Return the option of `question` keyed `key`, or None.

    Args:
        question: A decision.
        key: An option key.

    Returns:
        The option, or None when no option has that key.
    """
    for found in question.options:
        if found.key == key:
            return found
    return None


def task_decisions(task: Task) -> list[Question]:
    """Return the decisions on `task`, in order.

    Args:
        task: The item to read.

    Returns:
        Its questions that have options.
    """
    return [question for question in task.questions if is_decision(question)]


def delegated_refusal(task: Task) -> TpError | None:
    """Return why `task` cannot close while a decision handed to the agent is unsettled, or None.

    Args:
        task: The item being closed.

    Returns:
        `E_OPEN_DECISION` naming the first such decision, or None when there is none.
    """
    open_ = [
        question
        for question in task_decisions(task)
        if state_of(question) is DecisionState.delegated
    ]
    if not open_:
        return None
    first = open_[0]
    return TpError(
        ErrorCode.E_OPEN_DECISION,
        f"{task.id} decision {first.n} was handed to the agent and is not settled yet",
        details={"id": task.id, "decisions": [question.n for question in open_]},
        hint=f'record the choice and why: tp question decide {task.id} {first.n} KEY --note "why"',
    )
