"""`tp merge-file`: the three-way merge of the plan files, as functions and as git's driver."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from taskplan.errors import ErrorCode, TpError
from taskplan.merge_events import merge_events_text
from taskplan.merge_fields import merge_fields, merge_list
from taskplan.merge_sides import Sides
from taskplan.merge_tasks import merge_tasks_text
from taskplan.models import Event, Task
from taskplan.store import dump_line, serialize_tasks
from tests.helpers import Runner

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
SOURCES = Sides(Path("base"), Path("ours"), Path("theirs"))


def _task(task_id: str = "T-0001", minutes: int = 0, **fields: Any) -> Task:
    """Return a task updated `minutes` after T0, with `fields` set."""
    data: dict[str, Any] = {
        "id": task_id,
        "title": f"Task {task_id}",
        "created_at": T0,
        "updated_at": T0 + timedelta(minutes=minutes),
    }
    data.update(fields)
    return Task.model_validate(data)


def _raw(task: Task) -> dict[str, Any]:
    """Return a task as the JSON object its line in tasks.jsonl holds."""
    return task.model_dump(mode="json")


def _note(minutes: int, text: str) -> dict[str, Any]:
    """Return a note written `minutes` after T0."""
    return {"ts": T0 + timedelta(minutes=minutes), "text": text}


def _event(minutes: int, action: str, target: str = "T-0001") -> str:
    """Return one line of events.jsonl, written `minutes` after T0."""
    ts = T0 + timedelta(minutes=minutes)
    event = Event(ts=ts, actor="agent", action=action, target=target)
    return dump_line(event.model_dump(mode="json"))


def _lines(*lines: str) -> str:
    """Return the text of a JSON-lines file holding `lines`."""
    return "".join(f"{line}\n" for line in lines)


def _merge_tasks(base: list[Task], ours: list[Task], theirs: list[Task]) -> str:
    """Return the merged tasks.jsonl text of three lists of tasks."""
    texts = Sides(serialize_tasks(base), serialize_tasks(ours), serialize_tasks(theirs))
    return merge_tasks_text(texts, SOURCES).text


def _merged_task(base: Task, ours: Task, theirs: Task) -> dict[str, Any]:
    """Return the single task merged from three versions of one task, as a JSON object."""
    text = _merge_tasks([base], [ours], [theirs])
    [line] = text.splitlines()
    return json.loads(line)


# The list merge


def test_lists_both_sides_added_to_hold_base_then_ours_then_theirs() -> None:
    merged = merge_list(["a"], ["a", "b", "c"], ["a", "c", "d"])
    assert merged == ["a", "b", "c", "d"]


def test_list_item_one_side_removed_stays_removed() -> None:
    assert merge_list(["a", "b"], ["a"], ["a", "b", "c"]) == ["a", "c"]


def test_list_items_may_be_objects() -> None:
    note_a, note_b = {"ts": "1", "text": "a"}, {"ts": "2", "text": "b"}
    assert merge_list([], [note_a], [note_b, note_a]) == [note_a, note_b]


# Fields, one task at a time


def test_a_field_changed_on_one_side_takes_that_side() -> None:
    base = _task(priority=2)
    ours = _task(minutes=5, priority=0)
    theirs = _task(minutes=9, title="Renamed")
    merged = _merged_task(base, ours, theirs)
    assert merged["priority"] == 0
    assert merged["title"] == "Renamed"
    assert merged["updated_at"] == "2026-12-01T09:09:00Z"
    assert merged["notes"] == []


def test_a_field_changed_alike_on_both_takes_that_value() -> None:
    merged = _merged_task(_task(), _task(minutes=1, status="done"), _task(minutes=2, status="done"))
    assert merged["status"] == "done"
    assert merged["notes"] == []


def test_a_list_both_sides_added_to_holds_base_then_ours_then_theirs() -> None:
    base = _task(tags=["a"], depends_on=["T-0009"])
    ours = _task(minutes=1, tags=["a", "b"], depends_on=["T-0009", "T-0008"])
    theirs = _task(minutes=2, tags=["a", "c", "b"], depends_on=["T-0009", "T-0007"])
    merged = _merged_task(base, ours, theirs)
    assert merged["tags"] == ["a", "b", "c"]
    assert merged["depends_on"] == ["T-0009", "T-0008", "T-0007"]


def test_notes_both_sides_added_are_all_kept() -> None:
    first = _note(0, "base note")
    base = _task(notes=[first])
    ours = _task(minutes=1, notes=[first, _note(1, "ours")])
    theirs = _task(minutes=2, notes=[first, _note(2, "theirs")])
    texts = [note["text"] for note in _merged_task(base, ours, theirs)["notes"]]
    assert texts == ["base note", "ours", "theirs"]


def test_a_scalar_changed_differently_takes_the_later_side_and_notes_the_other() -> None:
    base = _task(priority=2)
    ours = _task(minutes=30, priority=0)
    theirs = _task(minutes=10, priority=3)
    merged = _merged_task(base, ours, theirs)
    assert merged["priority"] == 0
    [note] = merged["notes"]
    assert note["ts"] == "2026-12-01T09:30:00Z"
    assert "priority" in note["text"]
    assert "3" in note["text"]
    assert "merge" in note["text"]


def test_the_later_side_wins_whichever_side_it_is() -> None:
    merged = _merged_task(_task(), _task(minutes=1, status="done"), _task(minutes=2, verify="x"))
    assert merged["status"] == "done"
    conflicted = _merged_task(
        _task(), _task(minutes=1, description="ours"), _task(minutes=2, description="theirs")
    )
    assert conflicted["description"] == "theirs"
    [note] = conflicted["notes"]
    assert '"ours"' in note["text"]
    assert note["ts"] == "2026-12-01T09:02:00Z"


def test_a_tie_on_updated_at_keeps_ours() -> None:
    merged = _merged_task(
        _task(), _task(minutes=1, description="ours"), _task(minutes=1, description="theirs")
    )
    assert merged["description"] == "ours"


def test_merge_fields_reports_each_field_it_decided() -> None:
    base = _raw(_task())
    ours = _raw(_task(minutes=1, description="ours", priority=0))
    theirs = _raw(_task(minutes=2, description="theirs", priority=1))
    result = merge_fields(Sides(base, ours, theirs))
    assert result.decided == ["priority", "description"]
    assert len(result.task["notes"]) == 2


def test_fields_this_version_does_not_know_are_merged_too() -> None:
    base = _raw(_task()) | {"future": 1}
    ours = _raw(_task(minutes=1)) | {"future": 2}
    theirs = _raw(_task(minutes=2)) | {"future": 1, "later": "x"}
    texts = Sides(*(dump_line(raw) + "\n" for raw in (base, ours, theirs)))
    [line] = merge_tasks_text(texts, SOURCES).text.splitlines()
    merged = json.loads(line)
    assert merged["future"] == 2
    assert merged["later"] == "x"


def test_questions_both_sides_asked_are_renumbered_apart() -> None:
    asked = {"n": 1, "ts": T0, "actor": "a", "text": "Which?"}
    ours = _task(minutes=1, questions=[asked | {"text": "Ours?"}])
    theirs = _task(minutes=2, questions=[asked | {"text": "Theirs?"}])
    questions = _merged_task(_task(), ours, theirs)["questions"]
    assert [(q["n"], q["text"]) for q in questions] == [(1, "Ours?"), (2, "Theirs?")]


# Whole files of tasks


def test_a_merge_that_changes_nothing_is_the_same_file() -> None:
    tasks = [_task("T-0001", tags=["x"]), _task("T-0002", notes=[_note(1, "ünïcode")])]
    text = serialize_tasks(tasks)
    assert merge_tasks_text(Sides(text, text, text), SOURCES).text == text


def test_tasks_added_on_one_side_are_kept() -> None:
    common = _task("T-0001")
    text = _merge_tasks([common], [common, _task("T-0002")], [common, _task("T-0003")])
    ids = [json.loads(line)["id"] for line in text.splitlines()]
    assert ids == ["T-0001", "T-0002", "T-0003"]


def test_the_same_task_added_alike_on_both_sides_is_not_a_collision() -> None:
    added = _task("T-0002")
    text = _merge_tasks([], [added], [added])
    assert text == serialize_tasks([added])


def test_the_same_id_added_differently_on_both_sides_is_a_collision() -> None:
    ours = [_task("T-0002", title="Ours"), _task("T-0003", title="A")]
    theirs = [_task("T-0002", title="Theirs"), _task("T-0003", title="B")]
    with pytest.raises(TpError) as caught:
        _merge_tasks([], ours, theirs)
    error = caught.value
    assert error.code is ErrorCode.E_CONFLICT
    assert error.details["ids"] == ["T-0002", "T-0003"]
    assert "T-0002" in error.message
    assert error.hint is not None
    assert "tp store renumber T-0002" in error.hint
    assert "incoming branch" in error.hint


def test_a_task_deleted_on_one_side_and_untouched_on_the_other_is_gone() -> None:
    kept, dropped = _task("T-0001"), _task("T-0002")
    text = _merge_tasks([kept, dropped], [kept], [kept, dropped])
    assert text == serialize_tasks([kept])


def test_a_task_deleted_on_one_side_but_changed_on_the_other_is_kept() -> None:
    changed = _task("T-0002", minutes=1, status="done")
    text = _merge_tasks([_task("T-0002")], [], [changed])
    assert text == serialize_tasks([changed])


def test_the_merge_is_deterministic() -> None:
    base, ours, theirs = [_task()], [_task(minutes=1, title="A")], [_task(minutes=2, title="B")]
    assert _merge_tasks(base, ours, theirs) == _merge_tasks(base, ours, theirs)


def test_an_empty_base_merges_two_new_files() -> None:
    text = _merge_tasks([], [_task("T-0001")], [_task("T-0002")])
    assert len(text.splitlines()) == 2


def test_a_corrupt_side_is_reported_with_its_file_and_line() -> None:
    texts = Sides("", "not json\n", "")
    with pytest.raises(TpError) as caught:
        merge_tasks_text(texts, SOURCES)
    assert caught.value.code is ErrorCode.E_CORRUPT
    assert caught.value.details == {"path": "ours", "line": 1}


# Events


def test_events_merge_to_the_union_in_timestamp_order() -> None:
    first = _event(0, "add")
    ours = _lines(first, _event(3, "start"))
    theirs = _lines(first, _event(1, "note"), _event(4, "done"))
    merged = merge_events_text(Sides(_lines(first), ours, theirs), SOURCES).text
    actions = [json.loads(line)["action"] for line in merged.splitlines()]
    assert actions == ["add", "note", "start", "done"]


def test_events_keep_each_side_order_within_one_timestamp() -> None:
    first = _event(0, "add")
    ours = _lines(first, _event(5, "ours-1"), _event(5, "ours-2"))
    theirs = _lines(first, _event(5, "theirs-1"))
    merged = merge_events_text(Sides(_lines(first), ours, theirs), SOURCES).text
    actions = [json.loads(line)["action"] for line in merged.splitlines()]
    assert actions == ["add", "ours-1", "ours-2", "theirs-1"]


def test_an_event_merge_that_changes_nothing_is_the_same_file() -> None:
    text = _lines(_event(0, "add"), _event(1, "note"))
    assert merge_events_text(Sides(text, text, text), SOURCES).text == text
    assert merge_events_text(Sides("", text, text), SOURCES).text == text


def test_a_corrupt_event_line_is_reported() -> None:
    with pytest.raises(TpError) as caught:
        merge_events_text(Sides("", "", "{}\n"), SOURCES)
    assert caught.value.code is ErrorCode.E_CORRUPT


# The command


def _write_sides(tmp_path: Path, texts: Sides[str]) -> Sides[Path]:
    """Write the three sides into `tmp_path`, as git hands them to a merge driver."""
    paths = Sides(tmp_path / "base.jsonl", tmp_path / "ours.jsonl", tmp_path / "theirs.jsonl")
    for path, text in zip(paths, texts, strict=True):
        path.write_text(text, encoding="utf-8", newline="\n")
    return paths


def _argv(kind: str, paths: Sides[Path]) -> list[str]:
    """Return `tp merge-file` arguments for `kind` and the three paths."""
    return ["merge-file", kind, str(paths.base), str(paths.ours), str(paths.theirs)]


def test_merge_file_writes_the_merged_tasks_to_ours(tp: Runner, tmp_path: Path) -> None:
    common = _task("T-0001")
    ours, theirs = [common, _task("T-0002")], [common, _task("T-0003")]
    texts = Sides(serialize_tasks([common]), serialize_tasks(ours), serialize_tasks(theirs))
    paths = _write_sides(tmp_path, texts)
    result = tp(*_argv("tasks", paths), "--json")
    assert result.code == 0, result.err
    assert result.data == {"file": "tasks", "path": str(paths.ours), "lines": 3, "decided": []}
    expected = serialize_tasks([common, _task("T-0002"), _task("T-0003")])
    assert paths.ours.read_bytes() == expected.encode("utf-8")


def test_merge_file_names_the_tasks_it_decided(tp: Runner, tmp_path: Path) -> None:
    texts = Sides(
        serialize_tasks([_task()]),
        serialize_tasks([_task(minutes=1, title="A")]),
        serialize_tasks([_task(minutes=2, title="B")]),
    )
    paths = _write_sides(tmp_path, texts)
    result = tp(*_argv("tasks", paths))
    assert result.code == 0, result.err
    assert "T-0001" in result.out
    assert json.loads(paths.ours.read_text(encoding="utf-8"))["title"] == "B"


def test_merge_file_merges_events(tp: Runner, tmp_path: Path) -> None:
    first = _event(0, "add")
    texts = Sides(_lines(first), _lines(first, _event(2, "b")), _lines(first, _event(1, "a")))
    paths = _write_sides(tmp_path, texts)
    result = tp("--json", *_argv("events", paths))
    assert result.code == 0, result.err
    assert result.data["lines"] == 3
    assert paths.ours.read_text(encoding="utf-8") == _lines(first, _event(1, "a"), _event(2, "b"))


def test_a_collision_exits_1_and_leaves_ours_alone(tp: Runner, tmp_path: Path) -> None:
    texts = Sides(
        "", serialize_tasks([_task(title="Ours")]), serialize_tasks([_task(title="Theirs")])
    )
    paths = _write_sides(tmp_path, texts)
    before = paths.ours.read_bytes()
    result = tp(*_argv("tasks", paths), "--json")
    assert result.code == 1
    assert result.error["code"] == "E_CONFLICT"
    assert "tp store renumber T-0001" in result.error["details"]["hint"]
    assert paths.ours.read_bytes() == before
    human = tp(*_argv("tasks", paths))
    assert human.code == 1
    assert "tp store renumber T-0001" in human.err
    assert result.out.count("\n") == 1
    assert paths.ours.read_bytes() == before


def test_merge_file_refuses_an_unknown_file_kind(tp: Runner, tmp_path: Path) -> None:
    paths = _write_sides(tmp_path, Sides("", "", ""))
    assert tp(*_argv("runs", paths)).code == 1


def test_merge_file_reports_a_missing_side(tp: Runner, tmp_path: Path) -> None:
    paths = _write_sides(tmp_path, Sides("", "", ""))
    missing = Sides(paths.base, paths.ours, tmp_path / "gone.jsonl")
    result = tp(*_argv("tasks", missing), "--json")
    assert result.code == 1
    assert "gone.jsonl" in result.error["message"]
