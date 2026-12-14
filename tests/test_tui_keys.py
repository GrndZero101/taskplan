"""The key table: its footer, its parity with the action keys, and its help."""

from pathlib import Path

import pytest

from taskplan.tui.bindings import ACTION_KEYS
from taskplan.tui.keys import KEYS, Group, Tab, footer_keys, help_rows, key_label


@pytest.mark.parametrize("tab", list(Tab))
def test_footer_is_at_most_ten_per_tab(tab: Tab) -> None:
    shown = footer_keys(tab)
    assert len(shown) <= 10
    assert all(key.group is not Group.act for key in shown)


def test_every_act_key_is_an_action_key() -> None:
    for key in KEYS:
        if key.act is not None:
            assert key.act in ACTION_KEYS, f"{key.keys}: {key.act!r} is no ACTION_KEYS key"


def test_every_action_key_has_a_key() -> None:
    declared = {key.act for key in KEYS if key.act is not None}
    assert set(ACTION_KEYS) <= declared


def test_help_lists_every_key() -> None:
    labels = [label for _, label, _ in help_rows()]
    for key in KEYS:
        for name in key.keys.split(","):
            assert any(key_label(name) in label.split(", ") for label in labels), name


def test_key_label() -> None:
    assert key_label("ctrl+u") == "Ctrl+U"
    assert key_label("question_mark") == "?"


def test_slash_finds_on_every_tab() -> None:
    assert ("Find", "/, Ctrl+F", "Find: narrow the rows as you type; Esc clears it") in help_rows()
    for tab in Tab:
        assert "Find" in [key.footer for key in footer_keys(tab)]


def test_tui_reference_lists_every_key() -> None:
    readme = (Path(__file__).parents[1] / "docs" / "reference" / "tui.md").read_text(
        encoding="utf-8"
    )
    for group, label, text in help_rows():
        row = f"| {group} | `{label}` | {text} |"
        assert row in readme, (
            f"docs/reference/tui.md lacks {row!r}; copy the key table from help_rows()"
        )
