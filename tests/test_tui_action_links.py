"""The detail pane's action row: which-key style chips, each a click target for its key."""

from taskplan.tui.action_links import KEY_STYLE, clickable_row, key_action
from taskplan.tui.click_map import target_at

ROW = "d done  N note  c copy…  · Space: all"


def test_each_key_sits_in_a_chip_before_its_label() -> None:
    text = clickable_row(ROW).content
    assert text.plain == " d  done   N  note   c  copy…   Space  all"
    keys = [
        text.plain[span.start : span.end] for span in text.spans if str(span.style) == KEY_STYLE
    ]
    assert keys == [" d ", " N ", " c ", " Space "]


def test_each_chip_runs_its_keys_action() -> None:
    row = clickable_row(ROW)
    plain = row.content.plain
    for word, action in (
        ("done", "done"),
        ("note", "note"),
        ("copy", "copy_menu"),
        ("all", "all_actions"),
    ):
        assert target_at(row.targets, plain.index(word), 0) == action, word
    assert target_at(row.targets, plain.index("done") + 5, 0) is None  # the gap between chips


def test_chips_wrap_between_items_never_inside_one() -> None:
    row = clickable_row(ROW, width=22)
    lines = row.content.plain.split("\n")
    assert lines == [" d  done   N  note", " c  copy…   Space  all"]
    assert target_at(row.targets, 1, 1) == "copy_menu"
    assert target_at(row.targets, lines[1].index("all"), 1) == "all_actions"


def test_a_key_not_in_the_table_is_shown_but_not_clickable() -> None:
    assert key_action("é") is None
    assert clickable_row("é odd").targets == ()
