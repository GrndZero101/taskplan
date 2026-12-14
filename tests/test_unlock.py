"""The unlock walk: what stands between a target and done, across projects (`unlock.build_unlock`).

Each test builds working stores from `Task` objects and serves the committed side of every
project from a dict through `WaitReader`, so no git is involved.
"""

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from rich.console import Console

from taskplan.config import Icons
from taskplan.errors import ErrorCode, TpError
from taskplan.models import Status, Task
from taskplan.remote import Committed, Unavailable
from taskplan.render.unlock import unlock_view as render_unlock_view
from taskplan.tui.unlock_rows import unlock_rows
from taskplan.unlock import (
    LABEL_WORDS,
    NOT_ON_MAIN,
    UnlockNode,
    UnlockTree,
    build_unlock,
    summary_text,
    unlock_data,
)
from taskplan.waits import WaitReader

STAMP = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _store(*tasks: Task) -> dict[str, Task]:
    """Return `tasks` by id."""
    return {task.id: task for task in tasks}


def _committed(name: str, statuses: dict[str, Status]) -> Committed:
    """Return project `name` as committed on main with `statuses`."""
    return Committed(name, Path(name), "main", None, statuses)


def _reader(*projects: Committed | Unavailable) -> WaitReader:
    """Return a reader serving `projects` by name."""
    served: dict[str, Committed | Unavailable] = {}
    for project in projects:
        served[project.name] = project
    return WaitReader(served.__getitem__)


def _labels(node: UnlockNode) -> list[tuple[str, str]]:
    """Return the tree under `node` in pre-order, as `(id, label)` pairs."""
    pairs = [(node.id, node.label)]
    for child in node.children:
        pairs.extend(_labels(child))
    return pairs


def test_milestone_walks_open_children() -> None:
    tasks = _store(
        _task("M-0001", kind="milestone"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", parent="M-0001", owner="human"),
        _task("T-0003", parent="M-0001", status=Status.done),
    )
    tree = build_unlock("p:M-0001", {"p": tasks}, _reader())
    assert _labels(tree.root) == [
        ("p:M-0001", "waiting"),
        ("p:T-0001", "agent"),
        ("p:T-0002", "you"),
    ]
    assert tree.leaves == {"agent": 1, "you": 1}
    assert tree.projects == ("p",)


def test_depends_on_chain_is_walked() -> None:
    tasks = _store(_task("T-0001"), _task("T-0002", depends_on=["T-0001"]))
    tree = build_unlock("p:T-0002", {"p": tasks}, _reader())
    assert _labels(tree.root) == [("p:T-0002", "waiting"), ("p:T-0001", "agent")]
    assert tree.root.title == "T-0002"


def test_wait_met_on_main_is_a_met_leaf() -> None:
    stores = {"p": _store(_task("T-0001", waits_on=["q:T-0001"]))}
    reader = _reader(_committed("q", {"T-0001": Status.done}))
    tree = build_unlock("p:T-0001", stores, reader)
    # Only `met` beneath: the task is a leaf an agent can start now; the met wait stays shown.
    assert _labels(tree.root) == [("p:T-0001", "agent"), ("q:T-0001", "met")]
    assert tree.leaves == {"agent": 1, "met": 1}
    assert tree.projects == ("p", "q")


def test_open_wait_is_walked_in_its_project() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:M-0001"])),
        "q": _store(_task("M-0001", kind="milestone"), _task("T-0001", parent="M-0001")),
    }
    reader = _reader(_committed("q", {"M-0001": Status.doing, "T-0001": Status.todo}))
    tree = build_unlock("p:T-0001", stores, reader)
    assert _labels(tree.root) == [
        ("p:T-0001", "waiting"),
        ("q:M-0001", "waiting"),
        ("q:T-0001", "agent"),
    ]


def test_wait_planned_but_unmerged_is_not_on_main() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:M-0002"])),
        "q": _store(_task("M-0002", kind="milestone"), _task("T-0003", parent="M-0002")),
    }
    reader = _reader(_committed("q", {}))
    tree = build_unlock("p:T-0001", stores, reader)
    assert _labels(tree.root) == [
        ("p:T-0001", "waiting"),
        ("q:M-0002", "waiting"),
        ("q:T-0003", "agent"),
    ]
    planned = tree.root.children[0]
    assert planned.not_on_main
    assert not tree.root.not_on_main
    assert not planned.children[0].not_on_main
    assert tree.leaves == {"agent": 1}


def test_wait_done_in_working_store_only() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:T-0001"])),
        "q": _store(_task("T-0001", status=Status.done)),
    }
    reader = _reader(_committed("q", {"T-0001": Status.todo}))
    tree = build_unlock("p:T-0001", stores, reader)
    assert _labels(tree.root) == [("p:T-0001", "waiting"), ("q:T-0001", "done_not_on_main")]
    assert tree.root.children[0].children == ()


def test_wait_on_missing_id_is_a_missing_leaf() -> None:
    stores = {"p": _store(_task("T-0001", waits_on=["q:T-0009"])), "q": _store()}
    reader = _reader(_committed("q", {}))
    tree = build_unlock("p:T-0001", stores, reader)
    missing = tree.root.children[0]
    assert (missing.id, missing.label, missing.title) == ("q:T-0009", "missing", "")
    assert missing.detail is not None
    assert "T-0009" in missing.detail
    assert tree.leaves == {"missing": 1}


def test_wait_into_unreadable_project_is_a_leaf() -> None:
    stores = {"p": _store(_task("T-0001", waits_on=["q:T-0001"]))}
    reader = _reader(Unavailable("q", "holds no .plan/"))
    tree = build_unlock("p:T-0001", stores, reader)
    unreadable = tree.root.children[0]
    assert (unreadable.id, unreadable.label) == ("q:T-0001", "unreadable")
    assert unreadable.detail == "holds no .plan/"
    assert tree.leaves == {"unreadable": 1}


def test_cycle_across_projects_terminates() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:T-0001"])),
        "q": _store(_task("T-0001", waits_on=["p:T-0001"])),
    }
    reader = _reader(
        _committed("p", {"T-0001": Status.todo}), _committed("q", {"T-0001": Status.todo})
    )
    tree = build_unlock("p:T-0001", stores, reader)
    assert _labels(tree.root) == [
        ("p:T-0001", "waiting"),
        ("q:T-0001", "waiting"),
        ("p:T-0001", "repeat"),
    ]
    assert tree.root.children[0].children[0].children == ()
    assert tree.leaves == {}


def test_shared_dependency_expands_once() -> None:
    tasks = _store(
        _task("M-0001", kind="milestone"),
        _task("T-0001", parent="M-0001", depends_on=["T-0003"]),
        _task("T-0002", parent="M-0001", depends_on=["T-0003"]),
        _task("T-0003"),
    )
    tree = build_unlock("p:M-0001", {"p": tasks}, _reader())
    assert _labels(tree.root) == [
        ("p:M-0001", "waiting"),
        ("p:T-0001", "waiting"),
        ("p:T-0003", "agent"),
        ("p:T-0002", "waiting"),
        ("p:T-0003", "repeat"),
    ]
    assert tree.leaves == {"agent": 1}


def test_cancelled_dependency_is_not_shown_and_leaves_its_task_stuck() -> None:
    tasks = _store(_task("T-0001", status=Status.cancelled), _task("T-0002", depends_on=["T-0001"]))
    tree = build_unlock("p:T-0002", {"p": tasks}, _reader())
    assert _labels(tree.root) == [("p:T-0002", "stuck")]
    assert tree.leaves == {"stuck": 1}


def test_cancelled_dependency_beside_an_open_one_still_marks_its_task_stuck() -> None:
    tasks = _store(
        _task("T-0001", status=Status.cancelled),
        _task("T-0002"),
        _task("T-0003", depends_on=["T-0001", "T-0002"]),
    )
    tree = build_unlock("p:T-0003", {"p": tasks}, _reader())
    assert _labels(tree.root) == [("p:T-0003", "stuck"), ("p:T-0002", "agent")]
    assert tree.leaves == {"stuck": 1, "agent": 1}


@pytest.mark.parametrize(
    ("fields", "label"),
    [
        ({"blocked_reason": "no key"}, "blocked"),
        ({"blocked_reason": "which store?", "needs_decision": True}, "you"),
    ],
)
def test_own_stopping_state_wins_over_open_work_beneath(
    fields: dict[str, object], label: str
) -> None:
    tasks = _store(
        _task("T-0001"), _task("T-0002", status=Status.blocked, depends_on=["T-0001"], **fields)
    )
    tree = build_unlock("p:T-0002", {"p": tasks}, _reader())
    assert _labels(tree.root) == [("p:T-0002", label), ("p:T-0001", "agent")]
    assert tree.leaves == {label: 1, "agent": 1}


def test_wait_on_a_cancelled_task_is_a_stuck_leaf() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:T-0001", "q:T-0002"])),
        "q": _store(
            _task("T-0001", status=Status.cancelled),
            _task("T-0002", status=Status.cancelled, depends_on=["T-0003"]),
            _task("T-0003"),
        ),
    }
    statuses = {"T-0001": Status.cancelled, "T-0002": Status.todo, "T-0003": Status.todo}
    tree = build_unlock("p:T-0001", stores, _reader(_committed("q", statuses)))
    assert _labels(tree.root) == [
        ("p:T-0001", "waiting"),
        ("q:T-0001", "stuck"),
        ("q:T-0002", "stuck"),
    ]
    details = [child.detail for child in tree.root.children]
    assert details == ["cancelled", "cancelled"]
    assert tree.leaves == {"stuck": 2}


def test_blocked_and_missing_dependencies_are_leaves() -> None:
    tasks = _store(
        _task("T-0001", status=Status.blocked, blocked_reason="no key"),
        _task("T-0002", depends_on=["T-0001", "T-0404"]),
    )
    tree = build_unlock("p:T-0002", {"p": tasks}, _reader())
    assert _labels(tree.root) == [
        ("p:T-0002", "waiting"),
        ("p:T-0001", "blocked"),
        ("p:T-0404", "missing"),
    ]
    assert tree.root.children[1].detail == "no T-0404 in p"


def test_planned_leaf_is_flagged_and_labelled_by_who_can_act() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:T-0005"])),
        "q": _store(_task("T-0005")),
    }
    tree = build_unlock("p:T-0001", stores, _reader(_committed("q", {})))
    assert _labels(tree.root) == [("p:T-0001", "waiting"), ("q:T-0005", "agent")]
    assert tree.root.children[0].not_on_main
    assert tree.leaves == {"agent": 1}


def test_stuck_planned_task_is_flagged_and_stuck() -> None:
    stores = {
        "p": _store(_task("T-0001", waits_on=["q:T-0005"])),
        "q": _store(
            _task("T-0004", status=Status.cancelled), _task("T-0005", depends_on=["T-0004"])
        ),
    }
    tree = build_unlock("p:T-0001", stores, _reader(_committed("q", {})))
    planned = tree.root.children[0]
    assert (planned.id, planned.label, planned.not_on_main) == ("q:T-0005", "stuck", True)
    assert planned.children == ()
    assert tree.leaves == {"stuck": 1}


def test_open_wait_the_working_store_lacks_is_a_leaf() -> None:
    stores = {"p": _store(_task("T-0001", waits_on=["q:T-0001", "r:T-0001"])), "q": _store()}
    reader = _reader(
        _committed("q", {"T-0001": Status.todo}), _committed("r", {"T-0001": Status.todo})
    )
    tree = build_unlock("p:T-0001", stores, reader)
    assert _labels(tree.root) == [
        ("p:T-0001", "waiting"),
        ("q:T-0001", "missing"),
        ("r:T-0001", "unreadable"),
    ]


def test_closed_target_has_nothing_beneath() -> None:
    tasks = _store(_task("T-0001"), _task("T-0002", status=Status.done, depends_on=["T-0001"]))
    tree = build_unlock("p:T-0002", {"p": tasks}, _reader())
    assert _labels(tree.root) == [("p:T-0002", "met")]
    assert tree.leaves == {}


@pytest.mark.parametrize("target", ["p:T-0404", "z:T-0001", "T-0001"])
def test_unknown_target_raises_not_found(target: str) -> None:
    with pytest.raises(TpError) as caught:
        build_unlock(target, {"p": _store(_task("T-0001"))}, _reader())
    assert caught.value.code is ErrorCode.E_NOT_FOUND


def test_unlock_data_is_nested_json() -> None:
    tasks = _store(_task("T-0001"), _task("T-0002", depends_on=["T-0001"]))
    data = unlock_data(build_unlock("p:T-0002", {"p": tasks}, _reader()))
    loaded = json.loads(json.dumps(data))
    child = loaded["root"]["children"][0]
    assert (child["id"], child["title"], child["label"]) == ("p:T-0001", "T-0001", "agent")
    assert child["detail"] is None
    assert child["not_on_main"] is False
    assert child["children"] == []
    assert loaded["leaves"] == {"agent": 1}
    assert loaded["projects"] == ["p"]


def test_summary_text_names_the_problems_first() -> None:
    root = UnlockNode("p:T-0001", "t", "waiting", None, ())
    tree = UnlockTree(
        root, {"agent": 6, "you": 3, "done_not_on_main": 1, "unreadable": 1}, ("a", "b", "c")
    )
    assert summary_text(tree) == (
        "left: 1 can't read · 3 you · 6 agent · 1 done, not on main · across 3 projects"
    )
    every = {"you": 1, "agent": 1, "blocked": 1, "stuck": 1, "missing": 1, "unreadable": 1}
    assert summary_text(UnlockTree(root, every, ("p",))) == (
        "left: 1 can't read · 1 missing · 1 stuck · 1 blocked · 1 you · 1 agent · across 1 projects"
    )


def test_summary_text_when_nothing_is_left() -> None:
    tree = UnlockTree(UnlockNode("p:T-0001", "t", "met", None, ()), {}, ("p",))
    assert summary_text(tree) == "nothing left · across 1 projects"


def test_summary_text_leaves_met_out_of_what_is_left() -> None:
    root = UnlockNode("p:T-0001", "t", "agent", None, ())
    assert summary_text(UnlockTree(root, {"agent": 1, "met": 2}, ("p", "q"))) == (
        "left: 1 agent · across 2 projects"
    )
    assert summary_text(UnlockTree(root, {"met": 2}, ("p", "q"))) == (
        "nothing left · across 2 projects"
    )


def test_cli_and_tui_word_a_repeat_and_a_planned_node_alike() -> None:
    planned = UnlockNode("q:T-0002", "u", "agent", None, (), not_on_main=True)
    repeat = UnlockNode("p:T-0001", "t", "repeat", None, ())
    tree = UnlockTree(UnlockNode("p:T-0001", "t", "waiting", None, (repeat, planned)), {}, ("p",))
    console = Console(width=100, record=True, file=io.StringIO())
    console.print(render_unlock_view(tree, Icons.ascii))
    lines = console.export_text().splitlines()
    rows = unlock_rows(tree)
    assert LABEL_WORDS["repeat"] == "see above"
    assert rows[1].cells[1] == "see above"
    assert lines[2].rstrip().endswith("see above")
    assert rows[2].cells[1] == f"agent{NOT_ON_MAIN}"
    assert lines[3].rstrip().endswith(f"agent{NOT_ON_MAIN}")


def test_met_wait_reached_twice_counts_as_met_both_times() -> None:
    stores = {
        "p": _store(
            _task("M-0001", kind="milestone"),
            _task("T-0001", parent="M-0001", waits_on=["q:T-0009"]),
            _task("T-0002", parent="M-0001", waits_on=["q:T-0009"]),
        )
    }
    reader = _reader(_committed("q", {"T-0009": Status.done}))
    tree = build_unlock("p:M-0001", stores, reader)
    assert _labels(tree.root) == [
        ("p:M-0001", "waiting"),
        ("p:T-0001", "agent"),
        ("q:T-0009", "met"),
        ("p:T-0002", "agent"),
        ("q:T-0009", "repeat"),
    ]
    assert tree.leaves == {"agent": 2, "met": 1}
    assert summary_text(tree) == "left: 2 agent · across 2 projects"


def test_missing_node_reached_twice_stays_open_work() -> None:
    tasks = _store(
        _task("M-0001", kind="milestone"),
        _task("T-0001", parent="M-0001", depends_on=["T-0404"]),
        _task("T-0002", parent="M-0001", depends_on=["T-0404"]),
    )
    tree = build_unlock("p:M-0001", {"p": tasks}, _reader())
    assert _labels(tree.root) == [
        ("p:M-0001", "waiting"),
        ("p:T-0001", "waiting"),
        ("p:T-0404", "missing"),
        ("p:T-0002", "waiting"),
        ("p:T-0404", "repeat"),
    ]
    assert tree.leaves == {"missing": 1}
    assert summary_text(tree) == "left: 1 missing · across 1 projects"


def test_wait_into_a_project_whose_store_failed_names_why() -> None:
    stores = {"p": _store(_task("T-0001", waits_on=["q:T-0001", "r:T-0001"]))}
    reader = _reader(
        _committed("q", {"T-0001": Status.todo}), _committed("r", {"T-0001": Status.todo})
    )
    unreadable = {"q": "E_VALIDATION: bad config"}
    tree = build_unlock("p:T-0001", stores, reader, unreadable=unreadable)
    details = [(child.id, child.label, child.detail) for child in tree.root.children]
    assert details == [
        ("q:T-0001", "unreadable", "E_VALIDATION: bad config"),
        ("r:T-0001", "unreadable", "r's working store was not read"),
    ]


def test_wait_missing_on_main_into_an_unreadable_store_is_unreadable() -> None:
    # main lacks q:M-0002, and q's working store, which might plan it, could not be read.
    stores = {"p": _store(_task("T-0001", waits_on=["q:M-0002"]))}
    unreadable = {"q": "E_VALIDATION: bad tasks.jsonl"}
    tree = build_unlock("p:T-0001", stores, _reader(_committed("q", {})), unreadable=unreadable)
    leaf = tree.root.children[0]
    assert (leaf.label, leaf.detail) == ("unreadable", "E_VALIDATION: bad tasks.jsonl")


DEEP = 1000


def _deep_chain(depth: int) -> dict[str, Task]:
    """Return a chain of `depth` tasks, each depending on the next: T-0001 on T-0002, and so on."""
    tasks: list[Task] = []
    for number in range(1, depth):
        tasks.append(_task(f"T-{number:04d}", depends_on=[f"T-{number + 1:04d}"]))
    tasks.append(_task(f"T-{depth:04d}"))
    return _store(*tasks)


def test_a_1000_deep_chain_builds_renders_and_dumps_without_recursion() -> None:
    tree = build_unlock("p:T-0001", {"p": _deep_chain(DEEP)}, _reader())
    assert tree.leaves == {"agent": 1}
    node = tree.root
    depth = 1
    while node.children:
        (node,) = node.children
        depth += 1
    assert (depth, node.id, node.label) == (DEEP, f"p:T-{DEEP:04d}", "agent")
    out = io.StringIO()
    Console(file=out, width=100, color_system=None).print(render_unlock_view(tree, Icons.ascii))
    lines = out.getvalue().splitlines()
    assert lines[1].startswith("p:T-0001")
    assert any(f"p:T-{DEEP:04d}" in line for line in lines)
    loaded = json.loads(json.dumps(unlock_data(tree)))
    assert loaded["root"]["children"][0]["id"] == "p:T-0002"
    assert len(unlock_rows(tree)) == DEEP
