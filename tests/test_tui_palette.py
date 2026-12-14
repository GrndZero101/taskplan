"""Which keys the Ctrl+P palette lists, and how it names them."""

from taskplan.tui.keys import KEYS, Group
from taskplan.tui.palette import palette_entries


def test_every_action_but_movement_is_listed() -> None:
    actions = {entry.action for entry in palette_entries()}
    wanted = {key.action for key in KEYS if key.group is not Group.move}
    assert actions == wanted - {"quit", "command_palette", "help"}


def test_an_entry_names_its_keys() -> None:
    find = next(entry for entry in palette_entries() if entry.action == "find")
    assert find.keys == "Key: / or Ctrl+F"
