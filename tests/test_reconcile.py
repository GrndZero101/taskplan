"""`tp plan reconcile`: the worksheet of orphans, their hints and the milestones to file them under."""

from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console

from taskplan.models import Task
from taskplan.reconcile import Hint, Link, summary_line, worksheet
from taskplan.render.reconcile import TIMES, worksheet_view
from tests.helpers import Runner

STAMP = datetime(2026, 1, 1, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    data: dict[str, object] = {
        "id": task_id,
        "title": f"Title {task_id}",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    data.update(fields)
    return Task.model_validate(data)


def _map(*tasks: Task) -> dict[str, Task]:
    return {task.id: task for task in tasks}


def test_summary_line_takes_the_first_text_line_and_cuts_it() -> None:
    assert summary_line("\n\n## Why\nrest") == "Why"
    assert summary_line("> quoted") == "quoted"
    cut = summary_line("x" * 130)
    assert len(cut) == 120
    assert cut.endswith("…")
    assert summary_line("") == ""


def test_hints_count_the_milestones_of_deps_and_dependents() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone"),
        _task("M-0002", kind="milestone"),
        _task("T-0001", parent="M-0001"),
        _task("T-0002", parent="M-0002"),
        _task("T-0003", parent="M-0001", depends_on=["T-0005"], status="done"),
        _task("T-0005", depends_on=["T-0001", "T-0002"]),
    )
    entry = worksheet(tasks, "off").orphans[0]
    assert entry.id == "T-0005"
    assert entry.hints == [Hint("M-0001", 2), Hint("M-0002", 1)]
    assert entry.depends_on == [Link("T-0001", "M-0001"), Link("T-0002", "M-0002")]
    assert entry.dependents == [Link("T-0003", "M-0001")]


def test_the_worksheet_lists_open_milestones_and_marks_the_inbox() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone"),
        _task("M-0002", kind="milestone", tags=["inbox"]),
        _task("M-0003", kind="milestone", status="done"),
        _task("T-0001", parent="M-0002"),
        _task("T-0002", parent="M-0002", status="done"),
    )
    sheet = worksheet(tasks, "new")
    assert sheet.mode == "new"
    assert [(m.id, m.children, m.inbox) for m in sheet.milestones] == [
        ("M-0001", 0, False),
        ("M-0002", 2, True),
    ]


def test_reconcile_json_and_human_output(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    assert tp("add", "Core", "--kind", "milestone").code == 0
    assert tp("add", "Loose").code == 0
    shown = tp("--json", "reconcile")
    assert shown.code == 0
    assert shown.data["mode"] == "off"
    assert shown.data["orphans"][0]["id"] == "T-0001"
    human = tp("reconcile")
    assert human.code == 0
    assert "T-0001" in human.out
    assert tp("edit", "T-0001", "--parent", "M-0001").code == 0
    assert "No orphans" in tp("reconcile").out


def test_the_worksheet_says_so_when_no_milestone_is_open() -> None:
    tasks = _map(_task("M-0001", kind="milestone", status="done"), _task("T-0001"))
    sheet = worksheet(tasks, "all")
    assert sheet.milestones == []
    assert "milestones:" in sheet.note
    assert "inbox" in sheet.note


def test_the_worksheet_has_no_note_when_a_milestone_is_open_or_nothing_is_orphaned() -> None:
    open_milestone = _map(_task("M-0001", kind="milestone"), _task("T-0001"))
    assert worksheet(open_milestone, "all").note == ""
    no_orphans = _map(_task("M-0001", kind="milestone", status="done"))
    assert worksheet(no_orphans, "all").note == ""


def test_reconcile_shows_the_no_open_milestone_note(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    assert tp("add", "Loose").code == 0
    shown = tp("--json", "reconcile")
    assert shown.code == 0
    assert "milestones:" in shown.data["note"]
    human = tp("reconcile")
    assert "No milestone is open" in human.out


def test_an_orphan_without_a_description_is_summarised_by_its_first_criterion() -> None:
    tasks = _map(_task("T-0001", acceptance=["first holds", "second holds"], refs=["docs/a.md"]))
    assert worksheet(tasks, "all").orphans[0].summary == "first holds"


def test_an_orphan_with_only_refs_is_summarised_by_them() -> None:
    tasks = _map(_task("T-0001", refs=["docs/a.md#one", "docs/b.md"]))
    assert worksheet(tasks, "all").orphans[0].summary == "refs: docs/a.md#one, docs/b.md"


def test_a_description_still_wins_over_criteria_and_refs() -> None:
    tasks = _map(_task("T-0001", description="Why", acceptance=["holds"], refs=["docs/a.md"]))
    assert worksheet(tasks, "all").orphans[0].summary == "Why"


def test_an_orphan_is_hinted_to_the_milestone_of_tasks_sharing_its_ref_file() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone"),
        _task("T-0001", parent="M-0001", refs=["docs/spec.md#one"]),
        _task("T-0002", parent="M-0001", refs=["docs/other.md"]),
        _task("T-0003", refs=["docs/spec.md#two"]),
    )
    entry = worksheet(tasks, "all").orphans[0]
    assert entry.id == "T-0003"
    assert entry.shares_refs == [Link("T-0001", "M-0001")]
    assert entry.hints == [Hint("M-0001", 1)]


def test_a_neighbour_by_both_dependency_and_ref_is_counted_once() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone"),
        _task("T-0001", parent="M-0001", refs=["docs/spec.md"]),
        _task("T-0002", depends_on=["T-0001"], refs=["docs/spec.md"]),
    )
    assert worksheet(tasks, "all").orphans[0].hints == [Hint("M-0001", 1)]


def test_a_hint_to_a_closed_milestone_is_marked_closed() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone", status="done"),
        _task("T-0001", parent="M-0001", status="done", refs=["docs/spec.md"]),
        _task("T-0002", refs=["docs/spec.md"]),
    )
    assert worksheet(tasks, "all").orphans[0].hints == [Hint("M-0001", 1, closed=True)]


def test_the_human_worksheet_marks_a_closed_hint() -> None:
    tasks = _map(
        _task("M-0001", kind="milestone", status="done"),
        _task("T-0001", parent="M-0001", status="done", refs=["docs/spec.md"]),
        _task("T-0002", refs=["docs/spec.md"]),
    )
    console = Console(width=200, record=True)
    console.print(worksheet_view(worksheet(tasks, "all")))
    assert f"M-0001{TIMES}1 (closed)" in console.export_text()
