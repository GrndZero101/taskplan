"""The project tab's one tree, with no Textual: filters, folds, locating a row, and `]`/`[`."""

from datetime import UTC, datetime

from rich.text import Text

from taskplan.models import Kind, Status, Task
from taskplan.tree import Tree, TreeOptions, build_tree
from taskplan.tui.project_rows import (
    DEFAULT_PALETTE,
    NOT_UNDER_KEY,
    PROJECT_COLUMNS,
    Located,
    TreeFilter,
    default_folded,
    empty_line,
    locate,
    palette_from,
    project_rows,
    row_task,
    showing_line,
)
from taskplan.tui.rows import Row
from taskplan.tui.yours import next_yours

STAMP = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
NONE: frozenset[str] = frozenset()
WHO = PROJECT_COLUMNS.index("Who")
STATE = PROJECT_COLUMNS.index("State")
TITLE = PROJECT_COLUMNS.index("Title")
ID = PROJECT_COLUMNS.index("ID")


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; an `M-` id is a milestone, a `C-` id a checkpoint."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    if task_id.startswith("C-"):
        data["kind"] = Kind.checkpoint
    data.update(fields)
    return Task.model_validate(data)


def _tree(*tasks: Task, held: dict[str, list[str]] | None = None) -> Tree:
    """Return the tree of `tasks`, done work included, as the project tab builds it."""
    by_id = {task.id: task for task in tasks}
    return build_tree(by_id, [], held or {}, TreeOptions(with_done=True))


def _keys(rows: list[Row]) -> list[str]:
    """Return the rows' keys."""
    return [row.key for row in rows]


def _cell(row: Row, column: int) -> str:
    """Return the plain text of one cell."""
    cell = row.cells[column]
    return cell.plain if isinstance(cell, Text) else cell


def _done_and_open() -> Tree:
    """Return M-0001 open over a done task, and M-0002 done over a done task."""
    return _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001", status=Status.done),
        _task("M-0002", status=Status.done),
        _task("T-0002", parent="M-0002", status=Status.done),
    )


def test_remaining_hides_done_and_keeps_their_milestone_if_open() -> None:
    shown = project_rows("api", _done_and_open(), TreeFilter.remaining, NONE)
    assert _keys(shown.rows) == ["api:M-0001"]
    assert (shown.shown, shown.total) == (1, 4)


def test_all_shows_done() -> None:
    shown = project_rows("api", _done_and_open(), TreeFilter.all, NONE)
    assert _keys(shown.rows) == ["api:M-0001", "api:T-0001", "api:M-0002", "api:T-0002"]
    assert _cell(shown.rows[1], STATE) == "done"
    assert (shown.shown, shown.total) == (4, 4)


def _mixed() -> Tree:
    """Return M-0001 over the owner's blocked task, an agent's task and an agent's blocked one."""
    return _tree(
        _task("M-0001"),
        _task(
            "T-0001",
            parent="M-0001",
            owner="human",
            status=Status.blocked,
            blocked_reason="a key",
        ),
        _task("T-0002", parent="M-0001"),
        _task("T-0003", parent="M-0001", status=Status.blocked, blocked_reason="a key"),
    )


def test_yours_and_blocked_overlap() -> None:
    yours = project_rows("api", _mixed(), TreeFilter.yours, NONE)
    blocked = project_rows("api", _mixed(), TreeFilter.blocked, NONE)
    agents = project_rows("api", _mixed(), TreeFilter.agents, NONE)
    assert _keys(yours.rows) == ["api:M-0001", "api:T-0001"]
    assert _keys(blocked.rows) == ["api:M-0001", "api:T-0001", "api:T-0003"]
    assert _keys(agents.rows) == ["api:M-0001", "api:T-0002", "api:T-0003"]
    assert _cell(yours.rows[1], WHO) == "you"
    assert _cell(agents.rows[1], WHO) == "agent"
    assert _cell(yours.rows[1], STATE) == "blocked"


def test_folded_milestone_counts_hidden_rows() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", parent="M-0001"),
        _task("T-0003", parent="M-0001"),
        _task("T-0004", parent="M-0001", status=Status.done),
    )
    shown = project_rows("api", tree, TreeFilter.remaining, frozenset({"M-0001"}))
    assert _keys(shown.rows) == ["api:M-0001"]
    assert _cell(shown.rows[0], TITLE).endswith("(3)")
    assert shown.shown == 4


def test_milestone_state_is_its_percent_and_its_title_has_the_star() -> None:
    tree = _tree(
        _task("M-0001", title="Stage", focus=True),
        _task("T-0001", parent="M-0001", status=Status.done),
        _task("T-0002", parent="M-0001"),
    )
    row = project_rows("api", tree, TreeFilter.all, NONE).rows[0]
    assert _cell(row, WHO) == "-"
    assert _cell(row, STATE) == "50%"
    assert _cell(row, TITLE) == "Stage ★"
    folded = project_rows("api", tree, TreeFilter.all, frozenset({"M-0001"})).rows[0]
    assert _cell(folded, TITLE) == "Stage ★ (2)"


def test_default_folded_opens_focus_and_yours() -> None:
    tree = _tree(
        _task("M-0001", focus=True),
        _task("T-0001", parent="M-0001"),
        _task("M-0002"),
        _task("T-0002", parent="M-0002", owner="human"),
        _task("M-0003"),
        _task("T-0003", parent="M-0003"),
        _task("M-0004"),
        _task("T-0004", parent="M-0004", owner="human", status=Status.done),
    )
    assert default_folded(tree) == frozenset({"M-0003", "M-0004"})


def test_an_open_milestones_tasks_hang_under_it_as_a_tree() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", parent="M-0001"),
        _task("T-0003"),
    )
    shown = project_rows("api", tree, TreeFilter.remaining, NONE)
    ids = [_cell(row, ID) for row in shown.rows]
    assert ids == ["▾ M-0001", "  ├ T-0001", "  └ T-0002", "", "T-0003"]


def test_a_gate_keeps_its_flag_after_the_branch() -> None:
    tree = _tree(_task("M-0001"), _task("C-0001", parent="M-0001"))
    shown = project_rows("api", tree, TreeFilter.remaining, NONE)
    assert _cell(shown.rows[1], ID) == "  └ ⚑ C-0001"


def test_unparented_come_last_under_a_heading() -> None:
    tree = _tree(_task("T-0002"), _task("M-0001"), _task("T-0001", parent="M-0001"))
    shown = project_rows("api", tree, TreeFilter.remaining, NONE)
    assert _keys(shown.rows) == ["api:M-0001", "api:T-0001", NOT_UNDER_KEY, "api:T-0002"]
    assert _cell(shown.rows[2], TITLE) == "not under a milestone"
    assert shown.total == 3


def test_held_state_names_the_wait() -> None:
    tree = _tree(_task("T-0001"), held={"T-0001": ["platform:T-0031"]})
    row = project_rows("api", tree, TreeFilter.blocked, NONE).rows[1]
    assert _cell(row, STATE) == "held: platform:T-0031"


def test_a_gate_shown_twice_has_a_key_of_its_own() -> None:
    tree = _tree(_task("M-0001"), _task("C-0001", depends_on=["M-0001"]))
    shown = project_rows("api", tree, TreeFilter.remaining, NONE)
    assert _keys(shown.rows) == ["api:M-0001", "api:C-0001", NOT_UNDER_KEY, "api:C-0001#2"]


def test_locate_unfolds_the_parent() -> None:
    tree = _tree(_task("M-0001"), _task("T-0001", parent="M-0001"))
    found = locate("api", tree, TreeFilter.remaining, frozenset({"M-0001"}), "api:T-0001")
    assert found == Located(NONE, "api:T-0001", None)


def test_locate_hidden_by_filter_notes_it() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", parent="M-0001", owner="human"),
    )
    found = locate("api", tree, TreeFilter.yours, NONE, "api:T-0001")
    note = 'T-0001 is hidden by "yours" · v a shows it'
    assert found == Located(NONE, "api:M-0001", note)


def test_locate_a_milestone_the_filter_hides_notes_it() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("M-0002"),
        _task("T-0002", parent="M-0002", owner="human"),
    )
    found = locate("api", tree, TreeFilter.yours, NONE, "api:M-0001")
    note = 'M-0001 is hidden by "yours" · v a shows it'
    assert found == Located(NONE, "api:M-0002", note)
    shown = locate("api", tree, TreeFilter.remaining, NONE, "api:M-0001")
    assert shown == Located(NONE, "api:M-0001", None)


def test_locate_a_task_hidden_with_its_milestone_lands_on_a_shown_row() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", owner="human"),
    )
    found = locate("api", tree, TreeFilter.yours, NONE, "api:T-0001")
    assert found == Located(NONE, "api:T-0002", 'T-0001 is hidden by "yours" · v a shows it')


def test_locate_a_hidden_loose_task_with_nothing_shown_stays_put() -> None:
    tree = _tree(_task("T-0001"))
    found = locate("api", tree, TreeFilter.yours, NONE, "api:T-0001")
    assert found == Located(NONE, None, 'T-0001 is hidden by "yours" · v a shows it')


def test_locate_a_row_elsewhere_changes_nothing() -> None:
    tree = _tree(_task("M-0001"), _task("T-0001", parent="M-0001"))
    folded = frozenset({"M-0001"})
    found = locate("api", tree, TreeFilter.remaining, folded, "web:T-0001")
    assert found == Located(folded, "web:T-0001", None)


def test_next_yours_wraps() -> None:
    keys = ["a", "#h", "b", "c", "d"]
    yours = [True, True, False, False, True]
    assert next_yours(keys, yours, 4, 1) == 0
    assert next_yours(keys, yours, 0, -1) == 4
    assert next_yours(keys, yours, 0, 1) == 4
    assert next_yours(keys, yours, 2, -1) == 0
    assert next_yours(keys, [False] * 5, 0, 1) is None
    assert next_yours([], [], 0, 1) is None


def test_yours_flags_only_open_tasks_of_the_owners() -> None:
    tree = _tree(
        _task("M-0001"),
        _task("T-0001", parent="M-0001", owner="human", status=Status.done),
        _task("T-0002", parent="M-0001", owner="human"),
        _task("T-0003", parent="M-0001"),
    )
    shown = project_rows("api", tree, TreeFilter.all, NONE)
    assert _keys(shown.rows) == ["api:M-0001", "api:T-0001", "api:T-0002", "api:T-0003"]
    assert shown.yours == [False, False, True, False]
    assert next_yours(_keys(shown.rows), shown.yours, 2, 1) == 2


def test_yours_filter_with_nothing_yours() -> None:
    tree = _tree(_task("M-0001"), _task("T-0001", parent="M-0001"))
    shown = project_rows("api", tree, TreeFilter.yours, NONE)
    assert shown.rows == []
    assert shown.shown == 0
    assert shown.total == 2


def test_showing_line_names_the_filter_and_counts() -> None:
    shown = project_rows("api", _done_and_open(), TreeFilter.remaining, NONE)
    assert showing_line(TreeFilter.remaining, shown) == "showing: remaining · 1 of 4"


def test_empty_line_names_the_filter() -> None:
    assert empty_line("api", TreeFilter.yours) == "nothing of yours in api"
    assert empty_line("api", TreeFilter.remaining) == "nothing left in api"


def test_row_task_drops_the_repeat_and_names_no_heading() -> None:
    assert row_task("api:C-0001#2") == "api:C-0001"
    assert row_task("api:T-0001") == "api:T-0001"
    assert row_task(NOT_UNDER_KEY) is None
    assert row_task(None) is None


def test_palette_takes_the_theme_colours() -> None:
    palette = palette_from({"text-error": "#D17E92", "text-accent": "#FFC473", "text-success": "x"})
    assert palette.blocked == "#D17E92"
    assert palette.owner == "bold #FFC473"
    assert palette.done == DEFAULT_PALETTE.done
    assert palette.held == DEFAULT_PALETTE.held
