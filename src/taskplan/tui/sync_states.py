"""Which registered projects `S` fetches on the Projects tab, with no Textual.

`listed_states` reads the registry's entry states (`registry_check.entry_states`), as
`tp projects sync` does, and keeps those the snapshot loaded, readable or not, so `S` fetches the
projects the tab lists and no group `--group` left out.
"""

from ..registry import Registry
from ..registry_check import EntryState, entry_states
from .data import Snapshot


def listed_states(registry: Registry, snapshot: Snapshot) -> list[EntryState]:
    """Return the registry's entry states for the projects `snapshot` loaded, in registry order.

    Args:
        registry: The project registry.
        snapshot: The projects the TUI loaded, readable or not.

    Returns:
        One state per loaded project.
    """
    loaded = set(snapshot.projects) | {closed.name for closed in snapshot.closed}
    return [state for state in entry_states(registry) if state.name in loaded]
