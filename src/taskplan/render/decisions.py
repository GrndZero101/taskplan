"""The decisions feed for a person: one card per decision, with how to settle it."""

from rich.console import Group, RenderableType
from rich.text import Text

from ..decision_feed import DecisionEntry
from ..decisions import DecisionState
from ..models import DecisionMode

EMPTY = "No decisions wait on you."
RECOMMENDED = "recommended"


def _heading(entry: DecisionEntry) -> Text:
    """Return a card's first line: the item, the number, the question, and its mode and state."""
    text = Text()
    text.append(f"{entry.id} #{entry.n} ", style="bold")
    text.append(entry.question, style="bold")
    tags = [str(entry.mode)]
    if entry.state is not DecisionState.waiting:
        tags.append(str(entry.state))
    style = "red" if entry.mode is DecisionMode.blocking else "yellow"
    text.append(f"  [{' · '.join(tags)}]", style=style)
    return text


def _option_line(entry: DecisionEntry, index: int) -> Text:
    """Return one option's line: key, label, cost, and whether it is recommended."""
    option = entry.options[index]
    line = Text(f"  {option.key}) {option.label}")
    if option.cost:
        line.append(f" — {option.cost}", style="dim")
    if option.key == entry.recommended:
        line.append(f"  ★ {RECOMMENDED}", style="green")
    return line


def _footer(entry: DecisionEntry) -> Text:
    """Return how to settle the decision, or what it was settled as."""
    if entry.state is DecisionState.settled:
        return Text(f"  settled: {entry.answer}", style="dim")
    keys = "|".join(option.key for option in entry.options)
    ways = [keys]
    if entry.recommended:
        ways.append("--recommended")
    ways.append("--agent")
    return Text(f"  tp question decide {entry.id} {entry.n} {' | '.join(ways)}", style="dim")


def _card(entry: DecisionEntry) -> list[Text]:
    """Return the lines of one decision's card."""
    lines = [_heading(entry)]
    if entry.context:
        lines.append(Text(f"  {entry.context}", style="italic"))
    for index in range(len(entry.options)):
        lines.append(_option_line(entry, index))
    lines.append(_footer(entry))
    return lines


def decisions_view(entries: list[DecisionEntry]) -> RenderableType:
    """Return the feed as cards separated by blank lines, or a line saying there is none.

    Args:
        entries: The feed, in order.

    Returns:
        A renderable for a person.
    """
    if not entries:
        return Text(EMPTY, style="dim")
    lines: list[Text] = []
    for entry in entries:
        if lines:
            lines.append(Text(""))
        lines.extend(_card(entry))
    return Group(*lines)
