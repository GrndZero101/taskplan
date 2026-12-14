"""What a `tp ui` screen reads its rows from: the app, through `SnapshotHolder`, with no Textual."""

from typing import Protocol

from ..project_sync import ProjectSync
from ..registry import Registry
from .data import Snapshot
from .keys import Tab
from .split import Split


class SnapshotHolder(Protocol):
    """What a screen reads its rows from: the app, whose snapshot changes as the owner acts."""

    @property
    def snapshot(self) -> Snapshot:
        """The projects as last loaded."""
        ...

    @property
    def split(self) -> Split:
        """How the owner has divided each tab between its list and its detail pane."""
        ...

    @property
    def registry(self) -> Registry:
        """The project registry, for the projects a wait leads into outside the snapshot."""
        ...

    @property
    def synced(self) -> dict[str, ProjectSync]:
        """Where each project stood at the last sync, by name; empty before the first."""
        ...

    @property
    def nerd_font(self) -> bool:
        """Whether the terminal's font has Nerd Font glyphs, so the tab pills get rounded ends."""
        ...

    def say(self, message: str, severity: str = "information") -> None:
        """Show `message` as a note.

        Args:
            message: The text to show.
            severity: The Textual severity: `information`, `warning` or `error`.
        """
        ...

    def subject_of(self, tab: Tab) -> str | None:
        """Return what tab `tab` shows now.

        Args:
            tab: The tab asked about.

        Returns:
            Tab 3's project or tab 4's target, else None.
        """
        ...
