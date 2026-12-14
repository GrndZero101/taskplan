"""Tab 5 of `tp ui`, Decisions: every decision waiting on the owner, across every project.

`DecisionsScreen` lays `decision_rows.decision_rows` out, one row per decision in `tp question decisions`
order, keyed `project:ID#N`; `task_of` strips the `#N`, so every act key works on the decision's
item. Its detail pane opens with the decision's card (`decision_rows.card_markdown`), then the
item's own panel. `n` on a row (`TpApp.action_answer`) offers the options, the recommendation, the
hand-off to the agent and a custom answer. Enter opens the row's project. Every row is the
owner's, so `]` and `[` stop on each.
"""

import dataclasses
from typing import ClassVar

from textual.binding import BindingType

from ..decisions import is_decision
from .decision_rows import (
    DECISION_COLUMNS,
    NOTHING_DECIDES,
    card_markdown,
    decision_entries,
    decision_rows,
    number_of,
    task_key_of,
)
from .detail import selected_at
from .detail_panel import DetailPanel
from .detail_view import PanelView, task_view, text_view
from .holder import SnapshotHolder
from .keymap import footer_bindings
from .keys import Tab
from .list_screen import ListScreen
from .list_tables import ListTable
from .rows import Row
from .runbook import Runbook


class DecisionsScreen(ListScreen):
    """Tab 5: the decisions waiting on the owner, blocking first, then by what each frees."""

    tab: ClassVar[Tab] = Tab.decisions
    BINDINGS: ClassVar[list[BindingType]] = footer_bindings(Tab.decisions)
    COLUMNS: ClassVar[tuple[str, ...]] = DECISION_COLUMNS

    def __init__(self, holder: SnapshotHolder) -> None:
        """Show the decisions of `holder.snapshot`."""
        table = ListTable(id="decisions", classes="list", cursor_type="row")
        pane = DetailPanel("decisions-detail")
        super().__init__(holder, table, pane)

    def rows(self) -> list[Row]:
        """Return one row per decision waiting on the owner.

        Returns:
            The Decisions rows.
        """
        return decision_rows(decision_entries(self.holder.snapshot))

    def task_of(self, key: str | None) -> str | None:
        """Return the qualified id of the item row `key`'s decision is on.

        Args:
            key: A row key, or None for an empty table.

        Returns:
            `project:ID`, or None.
        """
        return task_key_of(key)

    def project_at(self, key: str | None) -> str | None:
        """Return the project of row `key`, which Enter opens.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The project's name, or None.
        """
        current = selected_at(self.holder.snapshot, self.task_of(key))
        return current.project if current is not None else None

    def yours(self) -> list[bool]:
        """Return a flag per row: every decision here waits on the owner.

        Returns:
            True for each row.
        """
        return [True for _ in self.row_keys()]

    def panel_view(self, key: str | None) -> PanelView:
        """Return the decision's card, then its item's panel.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The panel's view.
        """
        snapshot = self.holder.snapshot
        current = selected_at(snapshot, self.task_of(key))
        number = number_of(key)
        if current is None or number is None or number > len(current.task.questions):
            return text_view(self.detail_text(key))
        question = current.task.questions[number - 1]
        view = task_view(snapshot, current)
        if not is_decision(question) or view.runbook is None:
            return view
        markdown = f"{card_markdown(question)}\n\n{view.runbook.markdown}"
        return dataclasses.replace(view, runbook=Runbook(markdown, view.runbook.blocks))

    def detail_text(self, key: str | None) -> str:
        """Return the panel's text when no decision is under the cursor.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            That no decision waits, or a reload hint.
        """
        return NOTHING_DECIDES if key is None else f"{key} is not loaded; press r to reload"
