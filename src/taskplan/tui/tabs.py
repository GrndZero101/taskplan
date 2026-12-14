"""The tab bar along the top of every tab: the five tabs as pills, and a context line.

Each tab is a pill, as in a catppuccin tmux status line or a neovim tabline: a cap holding its
number, then its name. The shown tab's cap is the theme's accent colour and its name bright; the
others are muted. Colours are theme variables, so the bar follows the theme. With a Nerd Font
(`TP_NERD_FONT=1`) the pills get rounded ends. A click on a pill shows that tab.

The flow: a screen gathers a `BarState` (its own tab, the owner's count, tab 3's project, tab 4's
target, the decisions waiting and its own context) each time it re-reads its rows or is resized,
`tab_bar_text` lays it out as one line of `_pill`s, and the screen's `TabBar` shows it.
"""

from dataclasses import dataclass

from textual.content import Content

from .click_map import Clickable, ClickableStatic, ClickTarget
from .keys import Tab

_GAP = " "
_CONTEXT = "$foreground-muted"
_NO_PROJECT = "—"
_LEFT_END = "\ue0b6"  # Nerd Font: a half circle opening a pill
_RIGHT_END = "\ue0b4"  # Nerd Font: a half circle closing it
# The two halves of a pill, shown and not: (cap colours, name colours).
_SHOWN = ("bold $background on $accent", "bold $foreground on $surface-lighten-2")
_HIDDEN = ("$background on $foreground-muted", "$foreground-muted on $surface-lighten-1")


@dataclass(frozen=True)
class BarState:
    """What the tab bar shows: which tab is on top, and what the others hold."""

    active: Tab
    mine_count: int
    project: str | None
    unlock_target: str | None
    context: str
    decisions_count: int = 0


def _name(tab: Tab, state: BarState) -> str:
    """Return the name tab `tab`'s pill shows after its number, with what it holds."""
    if tab is Tab.projects:
        return "Projects"
    if tab is Tab.mine:
        return f"Mine ({state.mine_count})"
    if tab is Tab.project:
        return state.project or _NO_PROJECT
    if tab is Tab.decisions:
        return f"Decisions ({state.decisions_count})"
    target = f" {state.unlock_target}" if state.unlock_target else ""
    return f"Unlock{target}"


def _number(tab: Tab) -> str:
    """Return tab `tab`'s number, the key that shows it."""
    return str(list(Tab).index(tab) + 1)


def _pill(tab: Tab, state: BarState, *, rounded: bool) -> Content:
    """Return tab `tab`'s pill: its number in a cap, then its name."""
    cap, name = _SHOWN if tab is state.active else _HIDDEN
    parts: list[tuple[str, str]] = []
    if rounded:
        parts.append((_LEFT_END, cap.rsplit(" on ", 1)[1]))
    parts.append((f" {_number(tab)} ", cap))
    parts.append((f" {_name(tab, state)} ", name))
    if rounded:
        parts.append((_RIGHT_END, name.rsplit(" on ", 1)[1]))
    return Content.assemble(*parts)


def tab_bar_text(state: BarState, width: int = 0, *, rounded: bool = False) -> Clickable:
    """Return the tab bar: a pill per tab, the shown one bright, each a click target, then context.

    Args:
        state: What the bar shows.
        width: The bar's width; the context is pushed to the right end when it fits.
        rounded: Whether to round the pills' ends, which needs a Nerd Font.

    Returns:
        The bar as one line, and where a click on each pill shows its tab.
    """
    text = Content(_GAP)
    targets: list[ClickTarget] = []
    for place, tab in enumerate(Tab):
        if place:
            text = Content.assemble(text, _GAP)
        pill = _pill(tab, state, rounded=rounded)
        start = text.cell_length
        targets.append(ClickTarget(0, start, start + pill.cell_length, f"show_tab('{tab.value}')"))
        text = Content.assemble(text, pill)
    if state.context:
        room = width - text.cell_length - len(state.context) - 1
        text = Content.assemble(text, " " * max(room, 2), (state.context, _CONTEXT))
    return Clickable(text, tuple(targets))


class TabBar(ClickableStatic):
    """One line at the top of a tab, a pill per tab; a click on a pill shows that tab."""
