"""Draw the owner's queue of `tp mine`: "Yours now", then "Coming up", one line per item.

An actionable item shows what to do, how much it frees, its milestone and its time; a coming-up
item shows what it waits on (`waits_label`): its frontier by who holds each part, or the label of
what holds it.
"""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ..queue import Queue, QueueItem
from ..taskstate import Frontier


def waits_label(frontier: Frontier) -> str:
    """Return `waits on C-0007, C-0008 (yours) · T-0031 (agent)`, each non-empty bucket once.

    Args:
        frontier: What a task waits on, bucketed by who must act.

    Returns:
        The label; just `waits` when every bucket is empty.
    """
    buckets = (
        (frontier.yours, "yours"),
        (frontier.agent, "agent"),
        (frontier.blocked, "blocked"),
        (frontier.stuck, "stuck"),
        (frontier.held, "held"),
    )
    parts = [f"{', '.join(ids)} ({name})" for ids, name in buckets if ids]
    return f"waits on {' · '.join(parts)}" if parts else "waits"


def _grid() -> Table:
    """Return a grid: id, title cut to fit, then what to do or what it waits on."""
    grid = Table.grid(padding=(0, 2), expand=True)
    grid.add_column(no_wrap=True, style="bold")
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(no_wrap=True, overflow="ellipsis", max_width=60)
    return grid


def _now_detail(item: QueueItem) -> str:
    """Return what to do, what it frees, its milestone and time."""
    parts = [item.action or "", f"frees {item.frees}"]
    if item.milestone:
        parts.append(item.milestone)
    if item.time:
        parts.append(item.time)
    return "   ".join(parts)


def _coming_detail(item: QueueItem) -> str:
    """Return what a coming-up item waits on."""
    if item.label:
        return item.label
    return waits_label(item.frontier) if item.frontier is not None else "waits"


def queue_view(queue: Queue) -> RenderableType:
    """Return the queue for a terminal; a heading per non-empty list.

    Args:
        queue: The queue to show.

    Returns:
        The renderable; `nothing waits on you` when both lists are empty.
    """
    parts: list[RenderableType] = []
    if queue.now:
        grid = _grid()
        for item in queue.now:
            grid.add_row(f"  {item.id}", item.title, Text(_now_detail(item), style="magenta"))
        parts.extend([Text("Yours now", style="bold"), grid])
    if queue.coming_up:
        grid = _grid()
        for item in queue.coming_up:
            grid.add_row(f"  {item.id}", item.title, Text(_coming_detail(item), style="yellow"))
        parts.extend([Text("Coming up", style="bold"), grid])
    if not parts:
        parts.append(Text("nothing waits on you"))
    return Group(*parts)
