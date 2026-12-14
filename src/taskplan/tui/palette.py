"""tp ui's actions in the Ctrl+P command palette, for someone who searches rather than remembers.

The flow: `palette_entries(KEYS)` picks the keys worth a palette line (not plain movement, not the
quit and palette keys Textual lists itself) and names each by its help text and keys. `TpApp`
turns each into a Textual `SystemCommand` that runs the key's action, as pressing it would.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .keys import KEYS, Group, Key, key_label

# Keys the palette leaves out: Textual already lists Quit and Keys, and the palette opens itself.
_LEFT_OUT = frozenset({"quit", "command_palette", "help"})


@dataclass(frozen=True)
class PaletteEntry:
    """One palette line: what it is called, the keys that do it, and the action it runs."""

    title: str
    keys: str
    action: str


def _keys_text(key: Key) -> str:
    """Return how a person writes `key`'s keys, such as `/ or Ctrl+F`."""
    names = [key_label(name) for name in key.keys.split(",")]
    return " or ".join(names)


def palette_entries(keys: Sequence[Key] = KEYS) -> list[PaletteEntry]:
    """Return a palette entry for every key that does something other than move the cursor.

    Args:
        keys: The key table, usually `keys.KEYS`.

    Returns:
        The entries, in the table's order.
    """
    entries: list[PaletteEntry] = []
    for key in keys:
        if key.group is Group.move or key.action in _LEFT_OUT:
            continue
        entries.append(PaletteEntry(key.help, f"Key: {_keys_text(key)}", key.action))
    return entries
