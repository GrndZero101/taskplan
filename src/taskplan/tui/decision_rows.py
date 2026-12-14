"""The Decisions tab's data, with no Textual: its rows, a decision's card, and what `n` offers.

`decision_entries` reads the snapshot's projects into one feed (`decision_feed.build_feed` per
project, merged in feed order); `decision_rows` lays it out, one row per decision keyed
`project:ID#N` (`row_key`, read back by `task_key_of` and `number_of`). `card_markdown` is the
decision as the detail pane opens with it. `picks` is what `n` offers for a decision, in order:
each option (the recommended one marked), "as recommended" when there is a recommendation, "let
the agent decide", and a custom answer, each a `Pick` carrying the request it makes.
"""

from dataclasses import dataclass

from ..actions import Answer, Decide
from ..decision_feed import DecisionEntry, build_feed, merge_feeds
from ..models import Question
from .data import Snapshot
from .rows import Row

DECISION_COLUMNS = ("Item", "#", "Decision", "Mode", "Frees")
NOTHING_DECIDES = "No decisions wait on you."
CUSTOM = "Answer in your own words…"
AGENT = "Let the agent decide"
AS_RECOMMENDED = "As recommended"


@dataclass(frozen=True)
class Pick:
    """One choice `n` offers for a decision, and the request it makes; an `Answer` asks for text."""

    label: str
    request: Decide | Answer


def decision_entries(snapshot: Snapshot) -> list[DecisionEntry]:
    """Return the decisions waiting on the owner across the snapshot's projects, in feed order.

    Args:
        snapshot: The loaded projects.

    Returns:
        The feed, blocking first, then by what settling each frees.
    """
    feeds = [build_feed(project.tasks, name) for name, project in snapshot.projects.items()]
    return merge_feeds(feeds)


def row_key(entry: DecisionEntry) -> str:
    """Return the row key of a decision: `project:ID#N`.

    Args:
        entry: The decision.

    Returns:
        Its key.
    """
    return f"{entry.id}#{entry.n}"


def task_key_of(key: str | None) -> str | None:
    """Return the qualified task id of a decision row's key.

    Args:
        key: A row key, or None for an empty table.

    Returns:
        `project:ID`, or None.
    """
    return key.partition("#")[0] if key else None


def number_of(key: str | None) -> int | None:
    """Return the decision number of a row's key.

    Args:
        key: A row key, or None for an empty table.

    Returns:
        N, or None when the key names no decision.
    """
    if not key or "#" not in key:
        return None
    number = key.rpartition("#")[2]
    return int(number) if number.isdigit() else None


def decision_rows(entries: list[DecisionEntry]) -> list[Row]:
    """Return one row per decision, in `DECISION_COLUMNS` order.

    Args:
        entries: The feed.

    Returns:
        The rows.
    """
    return [
        Row(
            row_key(entry),
            (entry.id, str(entry.n), entry.question, str(entry.mode), str(entry.frees)),
        )
        for entry in entries
    ]


def card_markdown(question: Question) -> str:
    """Return a decision as the detail pane shows it first: question, context, options, how.

    Args:
        question: The decision.

    Returns:
        Markdown, with no code blocks, so the runbook after it keeps its block numbers.
    """
    lines = [f"### Decision {question.n} · {question.mode}", "", f"**{question.text}**", ""]
    if question.context:
        lines.extend([question.context, ""])
    for option in question.options:
        line = f"- **{option.key})** {option.label}"
        if option.cost:
            line = f"{line} — {option.cost}"
        if option.key == question.recommended:
            line = f"{line} ★ recommended"
        lines.append(line)
    lines.extend(["", "Press **n** to choose an option, take the recommendation, or hand it over."])
    return "\n".join(lines)


def picks(project: str | None, task_id: str, question: Question) -> list[Pick]:
    """Return what `n` offers for a decision, each with the request it makes.

    Args:
        project: The task's project.
        task_id: The task the decision is on.
        question: The decision.

    Returns:
        Each option, then as recommended (when there is a recommendation), the agent, and a
        custom answer.
    """
    found: list[Pick] = []
    for option in question.options:
        label = f"{option.key}) {option.label}"
        if option.cost:
            label = f"{label} — {option.cost}"
        if option.key == question.recommended:
            label = f"{label} (recommended)"
        found.append(Pick(label, Decide(project, task_id, question.n, choice=option.key)))
    if question.recommended is not None:
        request = Decide(project, task_id, question.n, recommended=True)
        found.append(Pick(AS_RECOMMENDED, request))
    found.append(Pick(AGENT, Decide(project, task_id, question.n, agent=True)))
    found.append(Pick(CUSTOM, Answer(project, task_id, question.n, "")))
    return found
