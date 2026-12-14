"""`tp tree`: every milestone, its health, and who holds each task."""

import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic_core import to_jsonable_python
from rich.console import Console

from taskplan.config import Icons
from taskplan.models import Kind, Status, Task
from taskplan.progress import project_progress
from taskplan.render.lines import (
    ASCII_LINES,
    NERD_LINES,
    UNICODE_LINES,
    Connectors,
    Indent,
    child_indents,
    connectors_for,
)
from taskplan.render.progress import AMBER
from taskplan.render.tree import render_tree
from taskplan.tree import TreeOptions, build_tree, tree_data
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
LONG = "Claude Code bypass mode by default inside every workbench, with an audit of each"


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`; a `C-` id is a checkpoint, an `M-` id a milestone."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    if task_id.startswith("C-"):
        data["kind"] = Kind.checkpoint
    if task_id.startswith("M-"):
        data["kind"] = Kind.milestone
    data.update(fields)
    return Task.model_validate(data)


def _sketch() -> dict[str, Task]:
    """Return the spec's sketch: M-0001 focused with nine children, M-0002 unfocused."""
    done = {"status": Status.done, "parent": "M-0001"}
    tasks = [
        _task("M-0001", title="M5f: Agent workbench guardrails", focus=True),
        _task("M-0002", title="M5e: Zero to Hero"),
        _task("T-0001", **done),
        _task("T-0002", **done),
        _task("T-0003", parent="M-0001", priority=1),
        _task("T-0004", parent="M-0001", priority=1, title=LONG),
        _task("T-0005", parent="M-0001"),
        _task("T-0006", parent="M-0001", depends_on=["T-0003", "T-0004"]),
        _task(
            "T-0007",
            parent="M-0001",
            status=Status.blocked,
            blocked_reason="decide",
            needs_decision=True,
        ),
        _task("T-0008", parent="M-0001", owner="human"),
        _task("C-0001", parent="M-0001", depends_on=["T-0006"]),
        _task("C-0002", depends_on=["M-0001"]),
        _task("T-0009", parent="M-0002"),
        _task("T-0010"),
    ]
    return {task.id: task for task in tasks}


def _data(options: TreeOptions | None = None) -> dict:
    """Return the sketch's tree as JSON data."""
    return tree_data(build_tree(_sketch(), [], {}, options or TreeOptions()))


def test_tree_json_shape() -> None:
    data = _data()
    milestones = data["milestones"]
    assert [item["id"] for item in milestones] == ["M-0001", "M-0002"]
    first = milestones[0]
    assert first["focus"] is True
    assert first["health"] == {"ready": 3, "doing": 0, "waiting": 2, "human": 2, "blocked": 0}
    assert first["progress"] == {"done": 2, "total": 9, "cancelled": 0, "parked": 0}
    assert [gate["id"] for gate in first["gates"]] == ["C-0001", "C-0002"]
    children = [child["id"] for child in first["children"]]
    assert children == ["T-0003", "T-0004", "T-0005", "T-0006", "T-0007", "T-0008"]
    assert all(child["owner"] in {"agent", "human"} for child in first["children"])
    assert first["children"][3]["waits_on"] == ["T-0003", "T-0004"]
    assert first["scope"] == {"focused_at": None, "at_focus": None, "added_since": None}
    assert milestones[1]["scope"] is None
    assert [row["id"] for row in data["unparented"]] == ["C-0002", "T-0010"]


def test_health_sums_to_open_children() -> None:
    first = _data()["milestones"][0]
    assert sum(first["health"].values()) == first["progress"]["total"] - 2


def test_depending_gate_counts_nowhere() -> None:
    tasks = {"M-0001": _task("M-0001"), "C-0001": _task("C-0001", depends_on=["M-0001"])}
    data = tree_data(build_tree(tasks, [], {}, TreeOptions()))
    milestone = data["milestones"][0]
    assert [gate["id"] for gate in milestone["gates"]] == ["C-0001"]
    assert milestone["progress"]["total"] == 0
    assert sum(milestone["health"].values()) == 0


def test_done_and_focus_filter_json() -> None:
    assert len(_data(TreeOptions(with_done=True))["milestones"][0]["children"]) == 8
    assert [item["id"] for item in _data(TreeOptions(focus_only=True))["milestones"]] == ["M-0001"]


def _text(
    *, width: int = 100, expand_all: bool = False, ascii_only: bool = False, done: bool = False
) -> str:
    """Return the sketch's tree rendered as plain text."""
    tree = build_tree(_sketch(), [], {}, TreeOptions(with_done=done))
    console = Console(width=width, file=io.StringIO(), record=True)
    icons = Icons.ascii if ascii_only else Icons.unicode
    console.print(render_tree(tree, expand_all=expand_all, icons=icons))
    return console.export_text()


def test_tree_text_folds() -> None:
    text = _text()
    assert "★ focus" in text
    assert "T-0005" in text
    assert "T-0009" not in text
    assert "✓ 2 done" in text
    assert "needs decision" in text
    assert "waits on T-0003, T-0004" in text
    assert "T-0009" in _text(expand_all=True)
    assert "T-0001" in _text(done=True)


def test_tree_rows_fit_width_60() -> None:
    lines = _text(width=60).splitlines()
    assert all(len(line) <= 60 for line in lines)
    assert any("T-0004" in line and "…" in line for line in lines)


def test_ascii_fallback() -> None:
    text = _text(ascii_only=True)
    assert "✓" not in text
    assert "[x] 2 done" in text


@pytest.fixture
def _json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report every command as JSON."""
    monkeypatch.setenv("TP_JSON", "1")


@pytest.mark.usefixtures("_json")
def test_tree_command(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M5f", "--kind", "milestone")
    tp("add", "M5e", "--kind", "milestone")
    tp("add", "Build", "--parent", "M-0001")
    tp("focus", "M-0001")
    data = tp("tree").data
    assert data["milestones"][0]["scope"]["at_focus"] == 1
    assert [item["id"] for item in tp("tree", "--focus").data["milestones"]] == ["M-0001"]
    assert [item["id"] for item in tp("tree", "M-0002").data["milestones"]] == ["M-0002"]
    assert tp("tree", "T-0001").error["code"] == "E_USAGE"
    assert tp("tree", "M-0404").error["code"] == "E_NOT_FOUND"
    assert "M5f" in tp("--no-json", "tree").out


def test_titles_survive_long_labels_at_width_60() -> None:
    tasks = {
        "M-0001": _task("M-0001", focus=True),
        "T-0016": _task("T-0016", status=Status.cancelled, replaced_by=["T-0051", "T-0052"]),
        "T-0002": _task("T-0002", parent="M-0001", title="Wire storage", depends_on=["T-0016"]),
        "T-0003": _task(
            "T-0003",
            parent="M-0001",
            title="Ship it",
            depends_on=["T-0010", "T-0011", "T-0012", "T-0013"],
        ),
    }
    console = Console(width=60, file=io.StringIO(), record=True)
    tree = build_tree(tasks, [], {}, TreeOptions())
    console.print(render_tree(tree, expand_all=False, icons=Icons.unicode))
    text = console.export_text()
    assert "Wire" in text
    assert "Ship" in text
    assert "T-0051" in text
    assert "T-0052" in text


def test_gate_of_a_folded_milestone_is_visible() -> None:
    tasks = {"M-0001": _task("M-0001"), "C-0001": _task("C-0001", depends_on=["M-0001"])}
    data = tree_data(build_tree(tasks, [], {}, TreeOptions()))
    assert [row["id"] for row in data["unparented"]] == ["C-0001"]


@pytest.mark.usefixtures("_json")
def test_tree_survives_a_corrupt_event_log(tp: Runner, store_root: Path) -> None:
    tp("add", "M5f", "--kind", "milestone")
    tp("focus", "M-0001")
    events = store_root / ".plan" / "events.jsonl"
    events.write_text(events.read_text(encoding="utf-8") + "<<<<<<< HEAD\n", encoding="utf-8")
    result = tp("tree")
    assert result.code == 0
    assert result.data["milestones"][0]["scope"]["at_focus"] is None


def test_tree_json_carries_the_project_progress() -> None:
    progress = _data()["progress"]
    assert progress == to_jsonable_python(project_progress(_sketch()))
    assert progress["focus"]["milestones"] == ["M-0001"]
    # Filters narrow the milestones shown, never the project's figure.
    assert _data(TreeOptions(focus_only=True))["progress"] == progress


def test_tree_opens_with_the_project_line() -> None:
    tree = build_tree(_sketch(), [], {}, TreeOptions())
    console = Console(width=100, file=io.StringIO(), record=True)
    console.print(render_tree(tree, expand_all=False, icons=Icons.ascii, name="estate"))
    first = console.export_text().splitlines()[0]
    figure = project_progress(_sketch())
    assert first.startswith("estate  ")
    assert f" {figure.percent}% · {figure.done} of {figure.total} · {figure.left} left" in first
    assert f" · {figure.milestones.done} of {figure.milestones.total} milestones · " in first
    assert figure.focus is not None
    assert first.endswith(f"focus {figure.focus.percent}%")
    assert "#" in first or "-" in first


def test_an_empty_tree_has_no_project_line() -> None:
    tree = build_tree({}, [], {}, TreeOptions())
    console = Console(width=100, file=io.StringIO(), record=True)
    console.print(render_tree(tree, expand_all=False, icons=Icons.unicode, name="estate"))
    assert console.export_text().splitlines()[0].startswith("no milestones or tasks yet")


def test_tree_names_a_registered_project_by_its_registered_name(tp: Runner, tmp_path: Path) -> None:
    root = tmp_path / "private"
    root.mkdir()
    assert tp("init", "--root", str(root), "--register", "estate").code == 0
    assert tp("--project", "estate", "add", "Lock the shares", "--verify", "pass").code == 0
    first = tp("--project", "estate", "tree").out.splitlines()[0]
    assert first.startswith("estate  ")


def test_the_bars_take_their_percent_colour() -> None:
    # Half done: the project's bar and the milestone's health bar are both amber.
    tasks = {
        "M-0001": _task("M-0001", focus=True),
        "T-0001": _task("T-0001", parent="M-0001", status=Status.done),
        "T-0002": _task("T-0002", parent="M-0001"),
    }
    stream = io.StringIO()
    # no_color=False: Rich would otherwise honour a NO_COLOR set in the caller's environment.
    console = Console(
        width=100, file=stream, force_terminal=True, color_system="truecolor", no_color=False
    )
    tree = build_tree(tasks, [], {}, TreeOptions())
    console.print(render_tree(tree, expand_all=False, icons=Icons.unicode))
    amber = "38;2;{};{};{}".format(*AMBER)
    lines = [line for line in stream.getvalue().splitlines() if "░" in line]
    assert len(lines) == 2
    assert all(amber in line for line in lines)


# Lines: --lines draws the tree's branches.


def _small() -> dict[str, Task]:
    """Return M-0001 focused with one done and one open child, an empty M-0002, a loose task."""
    tasks = [
        _task("M-0001", title="Ship", focus=True),
        _task("M-0002", title="Later"),
        _task("T-0001", parent="M-0001", status=Status.done),
        _task("T-0002", parent="M-0001", title="Open one"),
        _task("T-0003", title="Loose"),
    ]
    return {task.id: task for task in tasks}


def _drawn(icons: Icons, lines: Connectors | None) -> list[str]:
    """Return `_small` drawn 100 wide with `icons` and `lines`."""
    console = Console(width=100, file=io.StringIO(), record=True)
    tree = build_tree(_small(), [], {}, TreeOptions())
    console.print(render_tree(tree, expand_all=False, icons=icons, name="home", lines=lines))
    return console.export_text().splitlines()


def test_child_indents_end_with_the_last_corner() -> None:
    plain = Indent(head="", body="  ")
    assert child_indents(2, None, plain=plain) == [plain, plain]
    drawn = child_indents(3, UNICODE_LINES, plain=plain)
    assert [indent.head for indent in drawn] == ["├─ ", "├─ ", "└─ "]
    assert [indent.body for indent in drawn] == ["│  ", "│  ", "   "]
    assert child_indents(0, UNICODE_LINES, plain=plain) == []


def test_each_icon_set_has_its_lines() -> None:
    assert connectors_for(Icons.unicode) == UNICODE_LINES
    assert connectors_for(Icons.nerd).last == "╰─ "
    assert connectors_for(Icons.ascii) == ASCII_LINES
    for lines in (UNICODE_LINES, NERD_LINES, ASCII_LINES):
        widths = {len(lines.branch), len(lines.last), len(lines.stem), len(lines.gap)}
        assert widths == {3}


def test_lines_hang_milestones_and_rows_off_the_tree() -> None:
    lines = _drawn(Icons.unicode, UNICODE_LINES)
    assert lines[0].startswith("home ")
    assert lines[1].startswith("├─ M-0001 Ship")
    assert lines[2].startswith("│  ████░░░░ 1/2")
    assert lines[3].startswith("│  ├─ ✓ 1 done")
    assert lines[4].startswith("│  └─ ○ T-0002 Open one")
    assert lines[5].startswith("├─ M-0002 Later")
    assert lines[6].startswith("│  ░░░░░░░░ 0/0")
    assert lines[7].startswith("└─ (no milestone)")
    assert lines[8].startswith("   ░░░░░░░░ 0/1")


def test_ascii_lines() -> None:
    lines = _drawn(Icons.ascii, ASCII_LINES)
    assert lines[1].startswith("|- M-0001 Ship")
    assert lines[4].startswith("|  `- [ ] T-0002 Open one")
    assert lines[7].startswith("`- (no milestone)")


def test_without_lines_the_tree_is_unchanged() -> None:
    lines = _drawn(Icons.unicode, None)
    assert lines[1].startswith("M-0001 Ship")
    assert lines[3].startswith("  ✓ 1 done")
    assert lines[4].startswith("  ○ T-0002 Open one")
    assert lines[7].startswith("(no milestone)")
