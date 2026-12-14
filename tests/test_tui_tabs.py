"""The tab bar's line: a pill per tab, the shown one bright, the context at the right end."""

from textual.content import Content

from taskplan.tui.click_map import target_at
from taskplan.tui.keys import Tab
from taskplan.tui.tabs import BarState, tab_bar_text


def _styled(text: Content, word: str) -> list[str]:
    """Return the styles of the spans covering the text `word` in `text`."""
    start = text.plain.index(word)
    return [str(span.style) for span in text.spans if span.start <= start < span.end]


def test_bar_names_what_each_tab_holds() -> None:
    state = BarState(Tab.unlock, 7, "identity", "identity:M-0003", "")
    plain = tab_bar_text(state).content.plain
    for name in (
        " 1  Projects ",
        " 2  Mine (7) ",
        " 3  identity ",
        " 4  Unlock identity:M-0003 ",
        " 5  Decisions (0) ",
    ):
        assert name in plain, plain


def test_the_shown_tab_has_the_accent_cap() -> None:
    text = tab_bar_text(BarState(Tab.mine, 0, None, None, "")).content
    assert any("on $accent" in style for style in _styled(text, " 2 "))
    assert not any("$accent" in style for style in _styled(text, " 1 "))
    assert all("underline" not in str(span.style) for span in text.spans)


def test_every_pill_is_a_click_target() -> None:
    bar = tab_bar_text(BarState(Tab.mine, 0, None, None, ""))
    for tab, word in zip(Tab, ("Projects", "Mine", "—", "Unlock", "Decisions"), strict=True):
        column = bar.content.plain.index(word)
        assert target_at(bar.targets, column, 0) == f"show_tab('{tab.value}')", word
    assert target_at(bar.targets, 0, 0) is None


def test_rounded_pills_have_nerd_font_ends() -> None:
    plain = tab_bar_text(BarState(Tab.mine, 0, None, None, ""), rounded=True).content.plain
    assert plain.count("") == len(Tab)
    assert plain.count("") == len(Tab)
    assert "" not in tab_bar_text(BarState(Tab.mine, 0, None, None, "")).content.plain


def test_context_sits_at_the_right_end() -> None:
    text = tab_bar_text(
        BarState(Tab.project, 0, "identity", None, "identity · 40%"), width=100
    ).content
    assert text.cell_length == 99
    assert text.plain.endswith("  identity · 40%")


def test_context_follows_the_tabs_when_narrow() -> None:
    text = tab_bar_text(
        BarState(Tab.project, 0, "identity", None, "identity · 40%"), width=10
    ).content
    assert text.plain.endswith("Decisions (0)   identity · 40%")


def test_no_part_of_the_bar_is_a_textual_link() -> None:
    """Textual paints links in its own colour; the pills keep theirs by handling clicks themselves."""
    text = tab_bar_text(BarState(Tab.mine, 0, None, None, "ctx")).content
    assert all("@click" not in str(span.style) for span in text.spans)
