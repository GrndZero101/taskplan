"""Tab 4 of `tp ui`, Unlock: the chain of open work beneath one target, across projects.

`UnlockScreen` is built empty, showing a hint (`UNLOCK_HINT`), and the app fills it with
`retarget`. It remembers where the cursor was in every target it left, and goes back there when it
shows that one again. It walks its target afresh on each read (`unlock_view.unlock_view`), into
its title line and rows, from what the snapshot has read: its wait reader and the projects outside
its groups, so no read runs git again until a reload. Its row keys carry `#n` on a repeated id, so
`task_of` strips it; `refusal` says why a row in an unreadable project, or one its project's store
lacks, has no task to act on; a task's runbook ends with the chain's command. `]` and `[` stop on
a row whose Who is "you".
"""

from collections.abc import Mapping
from typing import ClassVar

from textual.binding import BindingType
from textual.widget import Widget
from textual.widgets import Static

from .detail import selected_at
from .detail_panel import DetailPanel
from .holder import SnapshotHolder
from .keymap import footer_bindings
from .keys import Tab
from .list_screen import ListScreen
from .list_tables import ListTable
from .rows import Row
from .unlock_rows import UNLOCK_COLUMNS
from .unlock_view import UnlockView, task_key, unlock_detail, unlock_refusal, unlock_view
from .yours import flagged, yours_flags

UNLOCK_HINT = "U on a task opens its chain here"


class UnlockScreen(ListScreen):
    """Tab 4: the chain of open work beneath one target, across projects, its summary on top."""

    tab: ClassVar[Tab] = Tab.unlock
    BINDINGS: ClassVar[list[BindingType]] = footer_bindings(Tab.unlock)
    COLUMNS: ClassVar[tuple[str, ...]] = UNLOCK_COLUMNS

    def __init__(self, holder: SnapshotHolder) -> None:
        """Show no target yet, but the hint; `retarget` fills it from `holder.snapshot`."""
        table = ListTable(id="unlock", cursor_type="row")
        pane = DetailPanel("unlock-detail")
        super().__init__(holder, table, pane)
        self.target: str | None = None
        self.places: dict[str, str] = {}
        self.title_line = Static(id="unlock-title", markup=False)
        self.view = UnlockView("", UNLOCK_HINT, [])

    def title_part(self) -> Widget:
        """Return the target's title and summary line.

        Returns:
            The title line.
        """
        return self.title_line

    def retarget(self, target: str | None) -> None:
        """Walk from qualified id `target` instead, in place, back where it was left in it.

        Args:
            target: The qualified id to walk from now, or None for none, which shows the hint.
        """
        if target != self.target:
            current = self.cursor_key()
            if self.target is not None and current is not None:
                self.places[self.target] = current
            self.wanted = self.places.get(target) if target is not None else None
            self.forget_find()
        self.target = target
        self.reload_if_shown()

    def subject(self) -> str | None:
        """Return the target walked from.

        Returns:
            Its qualified id, or None before one was opened.
        """
        return self.target

    def rows(self) -> list[Row]:
        """Return the chain's rows, as last walked.

        Returns:
            The target's row, then everything beneath it, in pre-order.
        """
        return self.view.rows

    def read_rows(self) -> None:
        """Walk the target again into the title and the table, and land the cursor."""
        holder = self.holder
        if self.target is None:
            self.view = UnlockView("", UNLOCK_HINT, [])
        else:
            self.view = unlock_view(holder.snapshot, self.target, holder.registry)
        self.title_line.update(self.view.title)
        super().read_rows()

    def find_parents(self, rows: list[Row]) -> Mapping[str, str]:
        """Return the row each row sits under in the chain, so a found row keeps its whole chain.

        Args:
            rows: The chain's rows, as last walked.

        Returns:
            Each row key but the target's, mapped to its parent row's key.
        """
        del rows
        return self.view.parents

    def yours(self) -> list[bool]:
        """Return whether each row's Who is "you", for `]` and `[`.

        Returns:
            One flag per row in the table, as last walked and narrowed.
        """
        return yours_flags(self.row_keys(), flagged(self.view.rows, self.view.yours))

    def task_of(self, key: str | None) -> str | None:
        """Return the qualified id of row `key`, without the `#n` a repeated row carries.

        Args:
            key: A row key, or None for an empty table.

        Returns:
            The qualified id, or None.
        """
        return task_key(key)

    def project_at(self, key: str | None) -> str | None:
        """Return the project of the task row `key`, when it is loaded; any other row is none.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The project's name, or None.
        """
        current = selected_at(self.holder.snapshot, task_key(key))
        return current.project if current is not None else None

    def panel_extra(self) -> str:
        """Return the command that prints the chain, to end a task's runbook with.

        Returns:
            `tp plan unlock TARGET` as a line; empty with no target.
        """
        return f"The chain: `$ tp plan unlock {self.target}`" if self.target is not None else ""

    def detail_text(self, key: str | None) -> str:
        """Return why the row names no task, then `tp plan unlock TARGET`; empty with no target.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The text for the detail panel.
        """
        if self.target is None:
            return ""
        return unlock_detail(self.holder.snapshot, self.view, key)

    def refusal(self, key: str | None) -> str | None:
        """Return why row `key` names no task here: no target, the chain unreadable, or the row's.

        Args:
            key: The row key under the cursor, or None for an empty table.

        Returns:
            The sentence to show, or None for a row whose task is loaded.
        """
        if self.target is None:
            return UNLOCK_HINT
        if self.view.problem:
            return f"{self.target} cannot be read; r reloads"
        return unlock_refusal(self.holder.snapshot, key, self.view.outside)
