"""The human view of the reconcile worksheet: a table of orphans and one of open milestones."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ..reconcile import Hint, MilestoneEntry, OrphanEntry, Worksheet

TIMES = chr(0xD7)


def _hint_text(hints: list[Hint]) -> str:
    """Return the hints as `M-0001` times its count, space-separated, a closed one marked."""
    return " ".join(_one_hint(hint) for hint in hints)


def _one_hint(hint: Hint) -> str:
    """Return one hint as `M-0001` times its count, with ` (closed)` after a closed milestone."""
    text = f"{hint.milestone}{TIMES}{hint.count}"
    return f"{text} (closed)" if hint.closed else text


def _orphan_table(orphans: list[OrphanEntry]) -> Table:
    """Return one row per orphan."""
    table = Table(title="Orphans", show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Kind")
    table.add_column("Title", overflow="fold")
    table.add_column("Summary", overflow="fold")
    table.add_column("Hints", no_wrap=True)
    for entry in orphans:
        table.add_row(entry.id, entry.kind, entry.title, entry.summary, _hint_text(entry.hints))
    return table


def _milestone_table(milestones: list[MilestoneEntry]) -> Table:
    """Return one row per open milestone."""
    table = Table(title="Milestones", show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Title", overflow="fold")
    table.add_column("Children", justify="right")
    table.add_column("Inbox", justify="center")
    for entry in milestones:
        table.add_row(entry.id, entry.title, str(entry.children), "*" if entry.inbox else "")
    return table


def worksheet_view(sheet: Worksheet) -> RenderableType:
    """Return the worksheet for a terminal.

    Args:
        sheet: The worksheet to show.

    Returns:
        The orphans and the open milestones as tables, the orphans and a note when no milestone is
        open, or a line saying there are no orphans.
    """
    if not sheet.orphans:
        return Text("No orphans: every open item is under a milestone.")
    if sheet.note:
        return Group(_orphan_table(sheet.orphans), Text(""), Text(sheet.note, style="yellow"))
    return Group(_orphan_table(sheet.orphans), Text(""), _milestone_table(sheet.milestones))
