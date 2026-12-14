"""Parked work in the views: status, list, show, tree, mine, the TUI's project rows and export.

Ids: M-0001 is the milestone made first, holding T-0001..T-0003; parking T-0002 creates the
Parked milestone, M-0002.
"""

from pathlib import Path

import pytest

from taskplan.docs import DocStore
from taskplan.render.markdown import ExportOptions, plan_markdown
from taskplan.store import Store
from taskplan.taskstate import State
from taskplan.tree import TreeOptions, build_tree
from taskplan.tui.project_rows import TreeFilter, default_folded, is_yours, project_rows
from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")


def _plan(tp: Runner) -> None:
    """Add M-0001 holding T-0001..T-0003, and park T-0002, which the owner would do."""
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    for title in ("One", "Two", "Three"):
        assert tp("add", title, "--parent", "M-0001", "--verify", OK_CMD).code == 0
    assert tp("edit", "T-0002", "--owner", "human").code == 0
    assert tp("park", "T-0002", "--reason", "paperkey later").code == 0


def _tasks(root: Path) -> dict:
    """Return the store's tasks by id."""
    return {task.id: task for task in Store.at(root).load_tasks()}


def test_status_reports_the_parked_tasks(tp: Runner) -> None:
    _plan(tp)
    data = tp("--json", "status").data
    assert data["parked"] == ["T-0002"]
    assert data["progress"]["parked"] == 1
    assert data["progress"]["total"] == 2
    assert "parked: 1" in tp("status").out


def test_status_says_nothing_of_parking_when_nothing_is(tp: Runner) -> None:
    assert tp("add", "One", "--verify", OK_CMD).code == 0
    assert "parked" not in tp("status").out


def test_list_parked_lists_only_parked_tasks(tp: Runner) -> None:
    _plan(tp)
    listed = tp("--json", "list", "--parked").data
    assert [item["id"] for item in listed] == ["T-0002"]
    table = tp("list").out
    row = next(line for line in table.splitlines() if "T-0002" in line)
    assert "parked" in row


def test_show_has_a_parked_row(tp: Runner) -> None:
    _plan(tp)
    out = tp("show", "T-0002").out
    assert "Parked" in out
    assert "paperkey later" in out
    assert "from M-0001" in out


def test_mine_never_lists_a_parked_task(tp: Runner) -> None:
    _plan(tp)
    assert "T-0002" not in tp("mine").out


def test_tree_lists_the_parked_milestone_last_with_parked_rows(
    tp: Runner, store_root: Path
) -> None:
    _plan(tp)
    assert tp("add", "Later", "--kind", "milestone").code == 0
    tree = build_tree(_tasks(store_root), [], {}, TreeOptions())
    assert [node.id for node in tree.milestones] == ["M-0001", "M-0003", "M-0002"]
    holding = tree.milestones[-1]
    assert [row.state for row in holding.children] == [State.parked]
    assert (holding.progress.total, holding.progress.parked) == (0, 1)
    out = tp("tree", "--all").out
    assert "1 parked" in out


def test_tui_rows_show_parked_work_as_remaining_but_nobody_s(store_root: Path, tp: Runner) -> None:
    _plan(tp)
    tree = build_tree(_tasks(store_root), [], {}, TreeOptions(with_done=True))
    parked_row = tree.milestones[-1].children[0]
    assert not is_yours(parked_row)
    assert "M-0002" in default_folded(tree)
    remaining = project_rows("api", tree, TreeFilter.remaining, frozenset())
    yours = project_rows("api", tree, TreeFilter.yours, frozenset())
    assert any(row.key == "api:T-0002" for row in remaining.rows)
    assert not any(row.key == "api:T-0002" for row in yours.rows)


def test_plan_export_puts_parked_work_last(store_root: Path, tp: Runner) -> None:
    _plan(tp)
    store = Store.at(store_root)
    docs = DocStore(store.paths.docs).all()
    text = plan_markdown(docs, _tasks(store_root), ExportOptions(project="api"))
    assert "### M-0002 Parked (1 parked)" in text
    assert "T-0002 Two — parked: paperkey later" in text
    assert text.index("M-0001 Ship") < text.index("M-0002 Parked")


def test_a_parked_owner_task_needs_no_steps_yet(tp: Runner) -> None:
    data = tp("--json", "add", "Print a paperkey", "--park", "--owner", "human").data
    codes = [warning["code"] for warning in data.get("warnings", [])]
    assert "no-steps" not in codes
    assert tp("--json", "unpark", data["id"]).code == 0
    check = tp("--json", "check").data
    assert "no-steps" in [warning["code"] for warning in check["warnings"]]
