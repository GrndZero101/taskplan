"""The table row, the Mine table's rows and the text of a refusal, with no Textual.

`Row` is every table's row: a key and its cells. `queue_rows` lays a `Snapshot` out as the Mine
table (`MINE_COLUMNS`), each section under a heading row whose key starts `#`, which the cursor
steps over: "Yours now" (`#now`, `_item_row` with the queue's verb in Do), "Coming up" (`#next`,
Do `waits`), each broken project (`#broken`; untracked ones are left out), then the agents' part
(`#agents`): by default one dim line counting the tasks an agent can take (`_agents_line`), and
with `agents` those tasks too (`agent_rows`, ordered as the queue orders: what each frees, then
priority). A task row is keyed by its qualified id, a broken project's by `!name`. `heading_of`
links each row to the heading above it. `mine_refusal` says why a Mine row has no task to act on.
`error_text` turns a refusal into the lines the app shows: message, hint, and a verify tail.
"""

from collections.abc import Sequence
from typing import NamedTuple

from rich.text import Text

from ..errors import TpError
from ..frees import frees_counts
from ..models import id_sort_key
from ..projects import split_qualified
from ..queue import QueueItem
from .advance import ready_ids
from .data import Snapshot, broken

CLOSED_PREFIX = "!"
HEADING = "#"
NOW_HEADING = "#now"
NEXT_HEADING = "#next"
BROKEN_HEADING = "#broken"
AGENTS_HEADING = "#agents"
MINE_COLUMNS = ("Project", "ID", "Title", "Do", "Frees")
WAITS = "waits"
_TAIL_LINES = 8


class Row(NamedTuple):
    """One row of a table: its key and its cells, in its table's column order.

    A cell is plain text, or `Text` already styled (the project tab's Who and State).
    """

    key: str
    cells: tuple[str | Text, ...]

    def texts(self) -> list[Text]:
        """Return the cells as `Text`, a plain one never read as markup.

        Returns:
            One `Text` per cell.
        """
        return [cell if isinstance(cell, Text) else Text(cell) for cell in self.cells]


class AgentItem(NamedTuple):
    """A task an agent can take now, as Mine lists it under `v a`."""

    project: str
    id: str
    title: str
    frees: int
    priority: int


def _heading(key: str, text: str, line: str = "") -> Row:
    """Return a heading row: `text` in the Project cell, and `line` in the Title cell."""
    return Row(key, (Text(text, style="bold"), "", Text(line, style="dim"), "", ""))


def _item_row(item: QueueItem, doing: str) -> Row:
    """Return the Mine row for one queue item, its qualified id split into Project and ID."""
    qualified = split_qualified(item.id)
    cells = (qualified.project or "", qualified.id, item.title, doing, str(item.frees))
    return Row(item.id, cells)


def _agent_order(item: AgentItem) -> tuple[int, int, str, tuple[str, int]]:
    """Return the queue's sort key: frees (most first), then priority, then project and id."""
    return (-item.frees, item.priority, item.project, id_sort_key(item.id))


def agent_items(snapshot: Snapshot) -> list[AgentItem]:
    """Return every task an agent can take now, across the readable projects.

    Args:
        snapshot: The loaded projects.

    Returns:
        Each ready task (`advance.ready_ids`), most freeing first, then by priority and id.
    """
    items: list[AgentItem] = []
    for project in snapshot.projects.values():
        frees = frees_counts(project.tasks)
        for task_id in ready_ids(project):
            task = project.tasks[task_id]
            item = AgentItem(
                project.name, task_id, task.title, frees.get(task_id, 0), task.priority
            )
            items.append(item)
    return sorted(items, key=_agent_order)


def _agent_row(item: AgentItem) -> Row:
    """Return the Mine row of a task an agent can take."""
    cells = (item.project, item.id, item.title, "agent", str(item.frees))
    return Row(f"{item.project}:{item.id}", cells)


def _agents_line(count: int, *, shown: bool) -> str:
    """Return `agents can take: N (v a shows them)`, or `hides` when they are shown."""
    toggle = "hides" if shown else "shows"
    return f"agents can take: {count} (v a {toggle} them)"


def _agents_part(snapshot: Snapshot, *, agents: bool) -> list[Row]:
    """Return the agents' line, or under `agents` their heading and rows."""
    items = agent_items(snapshot)
    line = _agents_line(len(items), shown=agents)
    if not agents:
        return [Row(AGENTS_HEADING, ("", "", Text(line, style="dim"), "", ""))]
    return [_heading(AGENTS_HEADING, "Agents", line), *(_agent_row(item) for item in items)]


def _section(key: str, title: str, rows: list[Row]) -> list[Row]:
    """Return `rows` under their heading, or nothing when there are none."""
    return [_heading(key, title), *rows] if rows else []


def queue_rows(snapshot: Snapshot, *, agents: bool = False) -> list[Row]:
    """Return every row of the Mine table, in order, each section under its heading.

    Args:
        snapshot: The loaded queue and the projects that could not be read.
        agents: Whether to list the tasks agents can take, rather than count them.

    Returns:
        "Yours now" (`#now`), "Coming up" (`#next`), the unreadable projects (`#broken`), each
        only when it has rows; then the agents' line, or their heading and rows (`#agents`).
    """
    now = [_item_row(item, item.action or "") for item in snapshot.queue.now]
    coming = [_item_row(item, WAITS) for item in snapshot.queue.coming_up]
    unreadable: list[Row] = []
    for project in broken(snapshot):
        title = f"{project.code}: {project.message}"
        unreadable.append(
            Row(f"{CLOSED_PREFIX}{project.name}", (project.name, "", title, "broken", ""))
        )
    rows = _section(NOW_HEADING, "Yours now", now)
    rows += _section(NEXT_HEADING, "Coming up", coming)
    rows += _section(BROKEN_HEADING, "Can't read", unreadable)
    return rows + _agents_part(snapshot, agents=agents)


def heading_of(rows: Sequence[Row]) -> dict[str, str]:
    """Return, for each row that is no heading, the key of the heading above it.

    Args:
        rows: A table's rows, in order.

    Returns:
        Each row key under a heading, mapped to that heading's key; a row above every heading is
        left out.
    """
    found: dict[str, str] = {}
    current: str | None = None
    for row in rows:
        if row.key.startswith(HEADING):
            current = row.key
        elif current is not None:
            found[row.key] = current
    return found


def mine_refusal(key: str | None) -> str | None:
    """Return why an action key finds no task on the Mine row `key`, or None for a task row.

    Args:
        key: The row key under the cursor, or None for an empty table.

    Returns:
        That there is nothing to act on, for an empty table or a heading (the cursor rests on
        one only when no other row is left); that the project cannot be read, for a broken
        project's row; None for a task row.
    """
    if key is None or key.startswith(HEADING):
        return "nothing to act on here"
    if key.startswith(CLOSED_PREFIX):
        return f"{key.removeprefix(CLOSED_PREFIX)} cannot be read; r reloads"
    return None


def error_text(error: TpError) -> str:
    """Return a refusal as the app shows it: message, hint, and the last lines of verify output.

    Args:
        error: The refusal to show.

    Returns:
        The message, then the hint and the verify output tail when it has them, one per line.
    """
    lines = [error.message]
    if error.hint:
        lines.append(error.hint)
    tail = error.details.get("output_tail") if error.details else None
    if isinstance(tail, str) and tail.strip():
        lines += ["verify output:", *tail.strip().splitlines()[-_TAIL_LINES:]]
    return "\n".join(lines)
