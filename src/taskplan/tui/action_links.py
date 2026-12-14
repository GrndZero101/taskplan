"""The detail pane's action row as which-key style chips: a click on `d done` does what `d` does.

Each item shows its key in a small chip in the theme's accent colour, then its label muted, as
which-key lists a neovim leader's keys. The items wrap between one another, never inside one.

The flow: `detail_view.action_row` writes the row as `key label` items two spaces apart, then
`· Space: all`. `clickable_row` splits it back on those gaps (`_items`), looks each item's key up
in `keys.KEYS` (`key_action`), draws it as a chip (`_chip`), and packs the chips into lines no
wider than the pane, noting where each sits so a click on it runs its action (`_pack`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from textual.content import Content

from .click_map import Clickable, ClickTarget
from .detail_view import SPACE_HINT
from .keys import KEYS, Key

_GAP = "  "
_SPACE_ACTION = "all_actions"
_SPACE_KEY = "Space"
_SPACE_LABEL = "all"
KEY_STYLE = "bold $accent on $surface-lighten-1"
LABEL_STYLE = "$foreground-muted"


@dataclass(frozen=True)
class RowItem:
    """One item of the action row: its key, what it does, and the action a click runs."""

    key: str
    label: str
    action: str | None


def key_action(key: str, keys: Sequence[Key] = KEYS) -> str | None:
    """Return the action of the key named `key`, as its binding runs it, or None for no such key.

    Args:
        key: One key name, such as `d` or `N`.
        keys: The key table to look in.

    Returns:
        The key's action, such as `done`.
    """
    for entry in keys:
        if key in entry.keys.split(","):
            return entry.action
    return None


def _items(row: str) -> list[RowItem]:
    """Return the row's items: the Space hint's, and each `key label` with its key's action."""
    items: list[RowItem] = []
    for part in row.split(_GAP):
        if not part:
            continue
        if part == SPACE_HINT:
            items.append(RowItem(_SPACE_KEY, _SPACE_LABEL, _SPACE_ACTION))
            continue
        key, _, label = part.partition(" ")
        items.append(RowItem(key, label, key_action(key)))
    return items


def _chip(item: RowItem) -> Content:
    """Return `item` as its key in a chip, then its label."""
    return Content.assemble((f" {item.key} ", KEY_STYLE), (f" {item.label}", LABEL_STYLE))


def _pack(items: list[RowItem], width: int) -> Clickable:
    """Return the items' chips on as few lines as fit `width`, breaking only between chips."""
    lines: list[Content] = []
    targets: list[ClickTarget] = []
    line = Content("")
    for item in items:
        chip = _chip(item)
        start = line.cell_length + len(_GAP) if line.cell_length else 0
        if line.cell_length and 0 < width < start + chip.cell_length:
            lines.append(line)
            line, start = Content(""), 0
        line = Content.assemble(line, _GAP, chip) if start else chip
        if item.action:
            targets.append(ClickTarget(len(lines), start, start + chip.cell_length, item.action))
    lines.append(line)
    return Clickable(Content("\n").join(lines), tuple(targets))


def clickable_row(row: str, width: int = 0) -> Clickable:
    """Return the action row `row` as chips, each a click target for its key's action.

    Args:
        row: The row, as `detail_view.action_row` wrote it.
        width: The pane's width; the chips wrap to fit it, or stay on one line when 0.

    Returns:
        The row's chips, and where a click on each runs its action.
    """
    return _pack(_items(row), width)
