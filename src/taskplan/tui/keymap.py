"""Textual's side of the key table: bindings, the footer, the help screen and the two-key menus.

The flow: `keys.KEYS` is the one declaration. `app_bindings(KEYS)` gives `TpApp.BINDINGS`, every
key bound and none shown; `footer_bindings(tab)` gives a screen's `BINDINGS`, the footer keys of
that tab, shown; `bindings_of(actions, tabs)` gives a widget's own, for keys it would otherwise
take first, shown as the footer of the tabs it sits on shows them. `HelpScreen` lists `keys.help_rows()`. A first key of a two-key command opens a
`ChordMenu`, which shows the second keys and dismisses with the action chosen, or None.
"""

from collections.abc import Collection, Sequence
from typing import ClassVar

from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import DataTable, OptionList, Static

from .keys import KEYS, Chord, Key, Tab, footer_keys, help_rows, key_label
from .once_modal import OnceModal
from .standing import legend, palette_from


def _bind(key: Key, *, show: bool, prefix: str) -> list[Binding]:
    """Return one binding per key name of `key`; only the first is shown, when `show`."""
    bindings: list[Binding] = []
    for place, name in enumerate(key.keys.split(",")):
        shown = show and place == 0
        description = key.footer or key.help
        binding = Binding(name, f"{prefix}{key.action}", description, show=shown)
        label = key.footer_key or key_label(name)
        bindings.append(binding.with_key(name, label) if shown else binding)
    return bindings


def app_bindings(keys: Sequence[Key]) -> list[BindingType]:
    """Return the app's bindings for `keys`: every key bound, none shown in the footer.

    Args:
        keys: The keys to bind, usually `keys.KEYS`.

    Returns:
        One hidden binding per key name.
    """
    bindings: list[BindingType] = []
    for key in keys:
        bindings.extend(_bind(key, show=False, prefix=""))
    return bindings


def footer_bindings(tab: Tab) -> list[BindingType]:
    """Return a screen's bindings for the footer: the footer keys of `tab`, shown.

    Args:
        tab: The tab the screen is.

    Returns:
        The bindings, with actions on the app, in table order.
    """
    bindings: list[BindingType] = []
    for key in footer_keys(tab):
        bindings.extend(_bind(key, show=True, prefix="app."))
    return bindings


def bindings_of(actions: Collection[str], tabs: Collection[Tab]) -> list[BindingType]:
    """Return the bindings of the keys whose action is in `actions`, for a widget's own.

    A widget's binding is found before the screen's and the app's, and the footer draws it in
    their place, so one that binds a key itself, as a table binds Enter, ↓ and ←, takes the key
    back with these, and shows it as the footer of its tabs would.

    Args:
        actions: The keys' actions, as `keys.KEYS` names them.
        tabs: The tabs the widget sits on.

    Returns:
        The bindings, with actions on the app; a key is shown when the footer of every one of
        `tabs` shows it (`Key.in_footer`).
    """
    bindings: list[BindingType] = []
    for key in KEYS:
        if key.action in actions:
            shown = all(key.in_footer(tab) for tab in tabs)
            bindings.extend(_bind(key, show=shown, prefix="app."))
    return bindings


class HelpScreen(OnceModal[None]):
    """Every key, grouped, and what each Projects state looks like; closed with Escape, `?` or `q`."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,question_mark,q", "close", "Close"),
    ]

    def compose(self) -> ComposeResult:
        """Lay out the keys in a table that scrolls when they do not fit.

        Yields:
            The dialog holding the table, the Projects tab's state legend, and its hint.
        """
        table: DataTable = DataTable(id="help-keys", show_header=False, cursor_type="none")
        table.add_columns("key", "does")
        previous = ""
        for group, label, text in help_rows():
            if group != previous:
                table.add_row(group.upper(), "")
                previous = group
            table.add_row(label, text)
        states = Static(legend(palette_from(self.app.theme_variables)), id="help-legend")
        hint = Static("Esc or ?: close", classes="hint")
        dialog = Vertical(table, states, hint, classes="dialog", id="help-dialog")
        dialog.border_title = "Keys"
        yield dialog

    def action_close(self) -> None:
        """Close the help."""
        self.finish(None)


class ChordMenu(OnceModal[str | None]):
    """The second keys of a two-key command; dismissed with the action chosen, or None.

    A letter runs its chord at once. For someone who does not know the letters, the arrows move a
    highlight that Enter runs, and a click runs a line. Escape, or any other key, cancels.
    """

    def __init__(self, title: str, chords: Sequence[Chord]) -> None:
        """Offer `chords` under `title`."""
        super().__init__()
        self.title_text = title
        self.chords = chords
        self.options = OptionList(*[f"{chord.key}  {chord.help}" for chord in chords], markup=False)

    def compose(self) -> ComposeResult:
        """List each second key and what it does.

        Yields:
            The dialog holding the choices and a hint.
        """
        dialog = Vertical(
            self.options,
            Static(CHORD_HINT, classes="hint"),
            classes="dialog chord-menu",
        )
        dialog.border_title = self.title_text
        yield dialog

    def on_mount(self) -> None:
        """Highlight the first line, so Enter has something to run."""
        self.options.highlighted = 0

    @on(OptionList.OptionSelected)
    def picked(self, event: OptionList.OptionSelected) -> None:
        """Run the line clicked, or the one Enter chose.

        Args:
            event: The option list's selection event.
        """
        event.stop()
        self.finish(self.chords[event.option_index].action)

    def on_key(self, event: events.Key) -> None:
        """Move the highlight, run it, run a chord by its letter, or cancel; once only.

        Keys typed fast can reach the menu after it chose but before it has gone; `finish`
        closes it once, and every key after the first is ignored here.

        Args:
            event: The key pressed.
        """
        event.stop()
        event.prevent_default()
        if self.finished:
            return
        if _move_highlight(self.options, event.key):
            return
        if event.key == "enter":
            self.options.action_select()
            return
        self.finish(_chord_action(self.chords, event.character))


CHORD_HINT = "letter, or ↑↓ Enter · Esc: cancel"


def _move_highlight(options: OptionList, key: str) -> bool:
    """Move `options`' highlight as `key` asks, if it is a move key.

    Returns:
        Whether `key` was a move key.
    """
    moves = {
        "up": options.action_cursor_up,
        "down": options.action_cursor_down,
        "home": options.action_first,
        "end": options.action_last,
        "pageup": options.action_page_up,
        "pagedown": options.action_page_down,
    }
    move = moves.get(key)
    if move is None:
        return False
    move()
    return True


def _chord_action(chords: Sequence[Chord], character: str | None) -> str | None:
    """Return the action of the chord `character` names, or None for any other key."""
    for chord in chords:
        if character == chord.key:
            return chord.action
    return None
