"""The find bar's narrowing, as plain functions: which rows a text keeps."""

from rich.text import Text

from taskplan.tui.find import narrow
from taskplan.tui.rows import Row


def _row(key: str, *cells: str | Text) -> Row:
    """Return a row keyed `key` with `cells`."""
    return Row(key, tuple(cells))


ROWS = [
    _row("#trust", Text("trust", style="bold"), ""),
    _row("api", "api", "40%"),
    _row("identity", "identity", "10%"),
    _row("#work", Text("work", style="bold"), ""),
    _row("web", "web", "90%"),
]


def _keys(rows: list[Row]) -> list[str]:
    """Return the keys of `rows`, in order."""
    return [row.key for row in rows]


def test_narrow_keeps_matching_rows_and_their_headings() -> None:
    assert _keys(narrow(ROWS, "web")) == ["#work", "web"]
    assert _keys(narrow(ROWS, "i")) == ["#trust", "api", "identity"]
    assert _keys(narrow(ROWS, "%")) == ["#trust", "api", "identity", "#work", "web"]


def test_narrow_keeps_no_heading_for_its_own_text() -> None:
    assert narrow(ROWS, "trust") == []


def test_narrow_keeps_a_milestone_whenever_one_of_its_children_is() -> None:
    rows = [
        _row("api:M-0001", "M-0001", "Stage"),
        _row("api:T-0001", "T-0001", "Rotate the keys"),
        _row("api:T-0002", "T-0002", "Write the docs"),
        _row("#unparented", Text("not under a milestone"), ""),
        _row("api:T-0003", "T-0003", "Rotate the keys"),
    ]
    parents = {"api:T-0001": "api:M-0001", "api:T-0002": "api:M-0001", "api:T-0003": "#unparented"}
    assert _keys(narrow(rows, "docs", parents)) == ["api:M-0001", "api:T-0002"]
    found = _keys(narrow(rows, "rotate", parents))
    assert found == ["api:M-0001", "api:T-0001", "#unparented", "api:T-0003"]
    assert _keys(narrow(rows, "stage", parents)) == ["api:M-0001"]


def test_narrow_follows_the_parents_up_the_chain() -> None:
    rows = [
        _row("#now", "Yours now"),
        _row("api:M-0001", "M-0001"),
        _row("api:T-0001", "T-0001", "Rotate"),
    ]
    parents = {"api:T-0001": "api:M-0001", "api:M-0001": "#now"}
    assert _keys(narrow(rows, "rotate", parents)) == ["#now", "api:M-0001", "api:T-0001"]


def test_narrow_survives_a_parent_loop() -> None:
    rows = [_row("a", "alpha"), _row("b", "beta")]
    assert _keys(narrow(rows, "beta", {"a": "b", "b": "a"})) == ["a", "b"]


def test_narrow_empty_is_identity() -> None:
    assert narrow(ROWS, "") == ROWS
    assert narrow(ROWS, "  	") == ROWS
    assert [row.key for row in narrow(ROWS, " web ")] == ["#work", "web"]
    assert narrow([], "anything") == []


def test_narrow_is_case_insensitive() -> None:
    rows = [_row("api:T-0001", "T-0001", Text("Rotate the KEYS")), _row("x", "Straße")]
    assert _keys(narrow(rows, "keys")) == ["api:T-0001"]
    assert _keys(narrow(rows, "t-0001")) == ["api:T-0001"]
    assert _keys(narrow(rows, "STRASSE")) == ["x"]


def test_narrow_by_key_finds_a_row_by_its_qualified_id() -> None:
    rows = [_row("api:M-0001", "M-0001", "Stage"), _row("api:T-0001", "T-0001", "Rotate")]
    parents = {"api:T-0001": "api:M-0001"}
    assert _keys(narrow(rows, "api:T-0001", parents)) == []
    assert _keys(narrow(rows, "API:t-0001", parents, by_key=True)) == ["api:M-0001", "api:T-0001"]
