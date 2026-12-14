"""The TUI's rows for the overview, Mine and unlock screens, built from plain data."""

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

from taskplan.board import ClosedProject
from taskplan.counts import holder_counts
from taskplan.models import Status, Task
from taskplan.queue import build_queue, merge_queues
from taskplan.registry import Registry
from taskplan.remote import Committed
from taskplan.tui.data import ProjectSnapshot, Snapshot
from taskplan.tui.overview import (
    FOLD_GROUP,
    HEADING_PREFIX,
    OVERVIEW_COLUMNS,
    focused_milestone,
    nearest_selectable,
    overview_rows,
    refusal,
    selectable_row,
    settled_row,
    untracked_line,
)
from taskplan.tui.rows import MINE_COLUMNS, Row, heading_of, queue_rows
from taskplan.tui.unlock_rows import unlock_layout, unlock_rows, unlock_summary
from taskplan.tui.unlock_view import task_key, unlock_detail, unlock_refusal, unlock_view
from taskplan.unlock import Label, UnlockNode, UnlockTree, summary_text
from taskplan.waits import WaitReader

STAMP = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _project(name: str, group: str | None, *tasks: Task) -> ProjectSnapshot:
    """Return a readable project holding `tasks`."""
    by_id = {task.id: task for task in tasks}
    queue = build_queue(by_id, {}, name)
    return ProjectSnapshot(name, Path(name), by_id, queue, group)


def _snapshot(*projects: ProjectSnapshot, closed: list[ClosedProject] | None = None) -> Snapshot:
    """Return a snapshot of `projects`."""
    merged = merge_queues(project.queue for project in projects)
    return Snapshot({project.name: project for project in projects}, closed or [], merged)


def _texts(row: Row) -> tuple[str, ...]:
    """Return a row's cells as plain strings."""
    return tuple(str(cell) for cell in row.cells)


def test_mine_splits_project_and_id() -> None:
    snapshot = _snapshot(_project("api", None, _task("T-0001", owner="human", title="Rotate")))
    rows = queue_rows(snapshot)
    assert MINE_COLUMNS == ("Project", "ID", "Title", "Do", "Frees")
    assert [row.key for row in rows] == ["#now", "api:T-0001", "#agents"]
    assert _texts(rows[0])[0] == "Yours now"
    assert _texts(rows[1]) == ("api", "T-0001", "Rotate", "do", "0")


def test_do_is_the_verb() -> None:
    tasks = (
        _task("T-0001", owner="human"),
        _task("C-0001", kind="checkpoint"),
        _task("T-0002", status="blocked", needs_decision=True, blocked_reason="asked"),
    )
    rows = {row.key: _texts(row) for row in queue_rows(_snapshot(_project("api", None, *tasks)))}
    assert rows["api:T-0001"][3] == "do"
    assert rows["api:C-0001"][3] == "approve"
    assert rows["api:T-0002"][3] == "answer"


def test_coming_up_reads_waits() -> None:
    tasks = (
        _task("T-0001"),
        _task("C-0001", kind="checkpoint", depends_on=["T-0001"]),
        _task("T-0002", owner="human", status="blocked", blocked_reason="vendor"),
        _task("T-0003", owner="human"),
    )
    rows = queue_rows(_snapshot(_project("api", None, *tasks)))
    keys = [row.key for row in rows]
    assert keys[:4] == ["#now", "api:T-0003", "#next", "api:C-0001"]
    assert _texts(rows[2])[0] == "Coming up"
    coming = [_texts(row) for row in rows[3:5]]
    assert [cells[3] for cells in coming] == ["waits", "waits"]
    assert {row.key for row in rows[3:5]} == {"api:C-0001", "api:T-0002"}


def test_agents_line_counts_agent_work() -> None:
    api = _project(
        "api",
        None,
        _task("T-0001"),
        _task("T-0002"),
        _task("T-0003", depends_on=["T-0002"]),
        _task("T-0004", status="doing"),
        _task("T-0005", owner="human"),
        _task("T-0006", depends_on=["T-0005"]),
    )
    web = _project("web", None, _task("T-0001", title="Lint"))
    snapshot = _snapshot(api, web)
    rows = queue_rows(snapshot)
    assert rows[-1].key == "#agents"
    assert _texts(rows[-1])[2] == "agents can take: 3 (v a shows them)"
    shown = queue_rows(snapshot, agents=True)
    at = [row.key for row in shown].index("#agents")
    assert _texts(shown[at])[0] == "Agents"
    assert _texts(shown[at])[2] == "agents can take: 3 (v a hides them)"
    agents = shown[at + 1 :]
    assert [row.key for row in agents] == ["api:T-0002", "api:T-0001", "web:T-0001"]
    assert _texts(agents[0]) == ("api", "T-0002", "T-0002", "agent", "1")
    assert _texts(agents[2])[2] == "Lint"


def test_broken_projects_sit_under_their_own_heading() -> None:
    closed = [
        ClosedProject("bad", "g", Path("bad"), "E_VALIDATION", "bad config"),
        ClosedProject("bare", "g", Path("bare"), "E_PROJECT_UNAVAILABLE", "no plan"),
    ]
    rows = queue_rows(_snapshot(closed=closed))
    assert [row.key for row in rows] == ["#broken", "!bad", "#agents"]
    assert _texts(rows[1]) == ("bad", "", "E_VALIDATION: bad config", "broken", "")
    assert _texts(rows[2])[2] == "agents can take: 0 (v a shows them)"


def test_heading_of_links_each_row_to_the_heading_above() -> None:
    tasks = (
        _task("T-0001"),
        _task("C-0001", kind="checkpoint", depends_on=["T-0001"]),
        _task("T-0002", owner="human"),
    )
    rows = queue_rows(_snapshot(_project("api", None, *tasks)), agents=True)
    assert heading_of(rows) == {
        "api:T-0002": "#now",
        "api:C-0001": "#next",
        "api:T-0001": "#agents",
    }


def test_overview_groups_projects_under_headings() -> None:
    snapshot = _snapshot(
        _project("b", "trust", _task("T-0001")),
        _project("a", "estate", _task("T-0001")),
        _project("c", None, _task("T-0001")),
    )
    rows = overview_rows(snapshot)
    assert [row.key for row in rows] == ["#estate", "a", "#trust", "b", "#", "c"]
    assert str(rows[4].cells[0]) == "▾ (no group) · 1 project"
    assert str(rows[5].cells[0]) == "  ● c"  # c has work for an agent: moving
    assert HEADING_PREFIX == "#"


def test_overview_counts_match_status() -> None:
    tasks = (
        _task("T-0001", owner="human"),
        _task("T-0002"),
        _task("T-0003", status="blocked", blocked_reason="x"),
    )
    project = _project("api", None, *tasks)
    counts = holder_counts(project.tasks, project.held)
    row = overview_rows(_snapshot(project))[1]
    expected = (counts.yours, counts.agents, counts.blocked_or_stuck, counts.held)
    assert row.cells[3:7] == tuple(str(count) for count in expected)


def test_overview_marks_broken_and_skips_untracked() -> None:
    closed = [
        ClosedProject("bad", "g", Path("bad"), "E_VALIDATION", "bad config"),
        ClosedProject("bare", "g", Path("bare"), "E_PROJECT_UNAVAILABLE", "no plan"),
    ]
    rows = overview_rows(_snapshot(closed=closed))
    assert [row.key for row in rows] == ["#g", "!bad"]
    assert rows[1].cells[1] == "broken"
    assert untracked_line(_snapshot(closed=closed)) == "1 untracked: bare"
    assert untracked_line(_snapshot()) == ""


def _node(
    node_id: str, label: Label, *children: UnlockNode, not_on_main: bool = False
) -> UnlockNode:
    """Return an unlock node."""
    return UnlockNode(node_id, node_id, label, None, children, not_on_main)


def test_unlock_rows_indent_and_unique_keys() -> None:
    root = _node(
        "p:M-1",
        "waiting",
        _node("p:T-1", "waiting", _node("p:T-3", "you")),
        _node("p:T-3", "repeat"),
        _node("q:T-9", "agent", not_on_main=True),
    )
    tree = UnlockTree(root, {"you": 1, "agent": 1}, ("p", "q"))
    rows = unlock_rows(tree)
    keys = [row.key for row in rows]
    assert len(set(keys)) == len(keys)
    assert keys[:3] == ["p:M-1", "p:T-1", "p:T-3"]
    assert rows[0].cells[0] == "p:M-1"
    assert rows[1].cells[0] == "  └ p:T-1"
    assert rows[2].cells[0] == "    └ p:T-3"
    assert rows[3].cells[1] == "see above"
    assert rows[4].cells[1] == "agent (not on main yet)"
    assert unlock_summary(tree) == summary_text(tree)


def test_unlock_layout_links_each_row_to_the_row_above_it_in_the_chain() -> None:
    root = _node(
        "p:M-1",
        "waiting",
        _node("p:T-1", "waiting", _node("p:T-3", "you")),
        _node("p:T-3", "repeat"),
    )
    laid = unlock_layout(UnlockTree(root, {"you": 1}, ("p",)))
    assert laid.rows == unlock_rows(UnlockTree(root, {"you": 1}, ("p",)))
    assert laid.parents == {"p:T-1": "p:M-1", "p:T-3": "p:T-1", "p:T-3#2": "p:M-1"}


def test_overview_done_and_focus_cells() -> None:
    tasks = (
        _task("M-0007", kind="milestone", title="Stage 4b: Build", focus=True),
        _task("M-0008", kind="milestone", title="Next", focus=True),
        _task("T-0001", parent="M-0007", status="done"),
        _task("T-0002", parent="M-0007"),
        _task("T-0003", parent="M-0007"),
    )
    row = overview_rows(_snapshot(_project("api", None, *tasks)))[1]
    assert str(row.cells[1]) == "33%"
    assert row.cells[OVERVIEW_COLUMNS.index("Focus")] == "M-0007 Stage 4b: Build 33% +1"
    bare = overview_rows(_snapshot(_project("api", None, _task("T-0001"))))[1]
    assert (str(bare.cells[1]), bare.cells[2], bare.cells[OVERVIEW_COLUMNS.index("Focus")]) == (
        "0%",
        "-",
        "-",
    )


KEYS = ["#trust", "api", "keys", "#work", "web"]


def test_selectable_row_skips_headings_both_ways() -> None:
    assert selectable_row(KEYS, 0, 1) == 1
    assert selectable_row(KEYS, 3, 1) == 4
    assert selectable_row(KEYS, 3, -1) == 2
    assert selectable_row(KEYS, 0, -1) is None
    assert selectable_row(KEYS, 5, 1) is None
    assert selectable_row(["#", "#x"], 0, 1) is None


def test_settled_row_keeps_a_project_else_the_first() -> None:
    assert settled_row(KEYS, "web") == 4
    assert settled_row(KEYS, "#work") == 1
    assert settled_row(KEYS, "gone") == 1
    assert settled_row(KEYS, None) == 1
    assert settled_row([], None) is None


def test_nearest_selectable_prefers_below() -> None:
    assert nearest_selectable(KEYS, 3) == 4
    assert nearest_selectable(KEYS, 2) == 2
    assert nearest_selectable(["a", "#b"], 1) == 0


def test_refusal_names_the_row() -> None:
    assert refusal(None) == "select a project or a task"
    assert refusal("#trust") == FOLD_GROUP
    assert refusal("api") == "open the project (Enter) to act on its tasks"
    assert refusal("!bad") == "bad cannot be read; r reloads"


def test_focused_milestone_is_the_first_by_id() -> None:
    tasks = (
        _task("M-0010", kind="milestone", focus=True),
        _task("M-0002", kind="milestone", focus=True),
        _task("M-0001", kind="milestone"),
    )
    assert focused_milestone(_project("api", None, *tasks)) == "M-0002"
    assert focused_milestone(_project("api", None, tasks[2])) is None


def test_unlock_row_keys_resolve_without_their_repeat_suffix() -> None:
    assert task_key("api:T-0001#2") == "api:T-0001"
    assert task_key("api:T-0001") == "api:T-0001"
    assert task_key(None) is None
    snapshot = _snapshot(_project("api", None, _task("T-0001")))
    assert unlock_refusal(snapshot, "api:T-0001#2") is None


def test_unlock_refusal_names_why_a_row_has_no_task() -> None:
    snapshot = _snapshot(_project("api", None, _task("T-0001")))
    assert unlock_refusal(snapshot, "gone:T-0001") == "gone:T-0001 cannot be read here"
    assert unlock_refusal(snapshot, "api:T-0404") == "api:T-0404 is not in its project's store"


def test_unlock_view_titles_the_target_and_names_the_command() -> None:
    tasks = (_task("M-0001", kind="milestone", title="Stage"), _task("T-0001", parent="M-0001"))
    snapshot = _snapshot(_project("api", None, *tasks))
    view = unlock_view(snapshot, "api:M-0001", Registry(version=1))
    assert view.title == "Unlock api:M-0001 Stage\nleft: 1 agent · across 1 projects"
    assert [row.key for row in view.rows] == ["api:M-0001", "api:T-0001"]
    detail = unlock_detail(snapshot, view, "gone:T-0001")
    assert detail == "gone:T-0001 cannot be read here\n\nThe chain: $ tp plan unlock api:M-0001"


def test_unlock_view_of_a_gone_target_says_why() -> None:
    snapshot = _snapshot(_project("api", None, _task("T-0001")))
    view = unlock_view(snapshot, "api:T-0404", Registry(version=1))
    assert view.rows == []
    assert view.problem is not None
    assert view.problem.startswith("api:T-0404 cannot be read")
    assert unlock_detail(snapshot, view, None) == view.problem


def test_unlock_view_names_why_a_closed_project_cannot_be_read() -> None:
    closed = [ClosedProject("q", None, Path("q"), "E_VALIDATION", "bad config")]
    loaded = _snapshot(_project("p", None, _task("T-0001", waits_on=["q:T-0001"])), closed=closed)
    served = {"q": Committed("q", Path("q"), "main", None, {"T-0001": Status.todo})}
    snapshot = dataclasses.replace(loaded, reader=WaitReader(served.__getitem__))
    view = unlock_view(snapshot, "p:T-0001", Registry(version=1))
    assert view.rows[1].cells[:2] == ("  └ q:T-0001", "can't read: E_VALIDATION: bad config")


def test_unlock_refusal_names_a_project_outside_the_groups_shown() -> None:
    grouped = _snapshot(_project("api", "trust", _task("T-0001")))
    snapshot = Snapshot(grouped.projects, [], grouped.queue, frozenset({"trust"}))
    outside = frozenset({"web"})
    assert unlock_refusal(snapshot, "web:T-0001#2", outside) == (
        "web:T-0001 is outside --group trust; tp ui without --group acts on it"
    )
    assert unlock_refusal(snapshot, "gone:T-0001", outside) == "gone:T-0001 cannot be read here"
    assert unlock_refusal(grouped, "web:T-0001", outside) == "web:T-0001 is not loaded; r reloads"


def test_unlock_view_fills_a_1000_deep_chain() -> None:
    depth = 1000
    tasks: list[Task] = []
    for number in range(1, depth):
        tasks.append(_task(f"T-{number:04d}", depends_on=[f"T-{number + 1:04d}"]))
    tasks.append(_task(f"T-{depth:04d}"))
    snapshot = _snapshot(_project("api", None, *tasks))
    view = unlock_view(snapshot, "api:T-0001", Registry(version=1))
    assert view.problem is None
    assert len(view.rows) == depth
    assert len(view.yours) == depth
    assert view.parents[f"api:T-{depth:04d}"] == f"api:T-{depth - 1:04d}"
    assert str(view.rows[-1].cells[0]).endswith(f"└ api:T-{depth:04d}")
