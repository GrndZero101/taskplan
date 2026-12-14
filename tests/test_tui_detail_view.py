"""The detail panel's content, with no Textual: fields, the action row, the numbered runbook."""

from datetime import UTC, datetime
from pathlib import Path

from taskplan.models import Task
from taskplan.queue import build_queue
from taskplan.tui.data import ProjectSnapshot, Snapshot
from taskplan.tui.detail_view import (
    NO_COMMAND,
    action_row,
    copy_chords,
    copy_note,
    header_fields,
    offers,
    selected_command,
    task_view,
)
from taskplan.tui.runbook import number_blocks
from taskplan.tui.selection import Selected

STAMP = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
TASK_LABELS = ["kind", "who", "state", "frees", "milestone", "deps", "waits", "verify", "dates"]


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _snapshot(*tasks: Task) -> Snapshot:
    """Return a snapshot of project `p` holding `tasks`."""
    by_id = {task.id: task for task in tasks}
    project = ProjectSnapshot("p", Path("p"), by_id, build_queue(by_id, {}, "p"))
    return Snapshot({"p": project}, [], project.queue)


def _sel(task: Task, *others: Task) -> Selected:
    """Return `task` selected in project `p`, beside `others`."""
    tasks = {one.id: one for one in (task, *others)}
    return Selected("p", task, tasks)


def test_number_blocks_in_order() -> None:
    text = "Run this:\n\n```sh\necho one\n```\n\nThen:\n\n    echo two\n\nDone."
    runbook = number_blocks(text)
    assert runbook.blocks == ["echo one", "echo two"]
    assert runbook.markdown == text


def test_blocks_in_lists_and_past_nine() -> None:
    parts = ["Steps:\n"]
    for number in range(1, 12):
        if number % 2:
            parts.append(f"{number}. step\n\n   ```\n   cmd {number}\n   ```\n")
        else:
            parts.append(f"```\ncmd {number}\n```\n")
    runbook = number_blocks("\n".join(parts))
    assert runbook.blocks == [f"cmd {number}" for number in range(1, 12)]
    chords = copy_chords(runbook, "p:T-0001", "tp task done p:T-0001", [])
    assert [chord.key for chord in chords] == [*"123456789", "i", "m"]
    assert chords[0].help == "cmd 1"


def test_a_block_on_a_list_marker_line_counts() -> None:
    bullets = "- ```sh\n  echo a\n  ```\n- next\n"
    steps = "1. ```\n   one\n   ```\n2. two\n"
    indented = "-     code\n- next\n"
    for text, block in ((bullets, "echo a"), (steps, "one"), (indented, "code")):
        runbook = number_blocks(text)
        assert runbook.blocks == [block]
        assert runbook.markdown == text


def test_no_blocks_leaves_markdown_unchanged() -> None:
    text = "Just words, `inline code`, and\n\n- a list\n"
    runbook = number_blocks(text)
    assert runbook.markdown == text
    assert runbook.blocks == []


def test_copy_chords_cut_a_long_first_line_and_skip_a_missing_command() -> None:
    runbook = number_blocks(f"```\n{'x' * 50}\nsecond\n```\n")
    chords = copy_chords(runbook, "p:T-0001", None, [])
    assert [chord.key for chord in chords] == ["1", "i"]
    assert len(chords[0].help) == 40
    assert chords[0].help.endswith("…")
    assert chords[1].help == "p:T-0001"


def test_action_row_lists_only_offered_keys() -> None:
    dep = _task("T-0001", status="done")
    gate = _task("C-0001", kind="checkpoint", depends_on=["T-0001"])
    row = action_row(offers(_sel(gate, dep), links=0))
    assert row.startswith("a approve")
    assert "d done" not in row
    assert "o links" not in row
    assert row.endswith("· Space: all")


def test_action_row_counts_the_links() -> None:
    row = action_row(offers(_sel(_task("T-0001")), links=2))
    assert "o links (2)" in row


def test_offers_agree_with_preconditions() -> None:
    dep = _task("T-0001")
    mine = _task("T-0002", owner="human", depends_on=["T-0001"])
    found = {offer.key: offer for offer in offers(_sel(mine, dep), links=0)}
    refusal = found["d"].refusal
    assert refusal is not None
    assert refusal.startswith("T-0002 depends on unfinished")
    assert found["o"].refusal == "no links"
    assert found["Y"].refusal == NO_COMMAND  # d is refused, so there is no command to copy
    for key in ("c", "N", "p"):
        assert found[key].refusal is None


def test_y_copy_command_is_offered_with_a_command() -> None:
    mine = _task("T-0001", owner="human")
    found = {offer.key: offer for offer in offers(_sel(mine), links=0)}
    assert found["d"].refusal is None
    assert found["Y"].refusal is None


def test_header_fields_are_fixed_per_kind() -> None:
    stage = _task("M-0001", kind="milestone", title="Stage")
    task = _task("T-0001", parent="M-0001")
    gate = _task("C-0001", kind="checkpoint", parent="M-0001")
    snapshot = _snapshot(stage, task, gate)
    tasks = snapshot.projects["p"].tasks
    for one in (task, gate):
        labels = [label for label, _ in header_fields(Selected("p", one, tasks), snapshot)]
        assert labels == TASK_LABELS
    labels = [label for label, _ in header_fields(Selected("p", stage, tasks), snapshot)]
    assert labels == ["state", "children", "waits", "verify", "dates"]


def test_missing_field_is_dash() -> None:
    task = _task("T-0001")
    snapshot = _snapshot(task)
    fields = dict(header_fields(Selected("p", task, snapshot.projects["p"].tasks), snapshot))
    for label in ("milestone", "deps", "waits", "verify"):
        assert fields[label] == "-", label


def test_header_fields_mark_done_dependencies_and_name_the_milestone() -> None:
    stage = _task("M-0001", kind="milestone", title="Stage", focus=True)
    done = _task("T-0001", status="done", parent="M-0001")
    open_ = _task("T-0002", parent="M-0001")
    task = _task("T-0003", owner="human", depends_on=["T-0001", "T-0002"], parent="M-0001")
    snapshot = _snapshot(stage, done, open_, task)
    tasks = snapshot.projects["p"].tasks
    fields = dict(header_fields(Selected("p", task, tasks), snapshot))
    assert fields["deps"] == "T-0001 ✓, T-0002"
    assert fields["milestone"] == "M-0001 Stage"
    assert fields["who"] == "human"
    assert fields["waits"] == "waits on T-0002 (agent)"
    milestone = dict(header_fields(Selected("p", stage, tasks), snapshot))
    assert milestone["children"] == "1/3 done"
    assert milestone["state"].endswith("33% · focus")


def test_task_view_shows_questions_the_verify_tail_and_the_command() -> None:
    asked = {"n": 1, "ts": STAMP, "actor": "agent", "text": "Docker inside?"}
    failed = {"ts": STAMP, "exit_code": 1, "duration_s": 0.1, "output_tail": "boom\n"}
    task = _task(
        "T-0001",
        title="Decide",
        description="Steps:\n1. ssh nas",
        questions=[asked],
        last_verify=failed,
    )
    snapshot = _snapshot(task)
    view = task_view(snapshot, Selected("p", task, snapshot.projects["p"].tasks))
    assert view.title == "p:T-0001 · Decide"
    assert view.runbook is not None
    markdown = view.runbook.markdown
    assert "1. ssh nas" in markdown
    assert "Q1: Docker inside?" in markdown
    assert "Last verify failed (exit 1)" in markdown
    assert "boom" in markdown
    assert markdown.rstrip().endswith("$ tp question answer p:T-0001 1 TEXT`")
    assert view.runbook.blocks == []


def test_copy_note_is_one_line() -> None:
    assert copy_note("block 2", "echo one\necho two") == "copied block 2: echo one…"
    assert copy_note("p:T-0001", None) == "copied p:T-0001"


def test_an_agents_plain_task_has_no_command() -> None:
    task = _task("T-0001")
    snapshot = _snapshot(task)
    selected = Selected("p", task, snapshot.projects["p"].tasks)
    assert selected_command(selected) is None
    view = task_view(snapshot, selected)
    assert view.runbook is not None
    assert "$ tp" not in view.runbook.markdown


def test_a_blocked_agent_task_copies_unblock() -> None:
    task = _task("T-0001", status="blocked", blocked_reason="no key")
    snapshot = _snapshot(task)
    selected = Selected("p", task, snapshot.projects["p"].tasks)
    assert selected_command(selected) == "tp task unblock p:T-0001"


def test_a_note_is_never_the_command() -> None:
    gate = _task("C-0001", kind="checkpoint", depends_on=["T-0001"])
    snapshot = _snapshot(_task("T-0001"), gate)
    selected = Selected("p", gate, snapshot.projects["p"].tasks)
    found = {offer.key: offer for offer in offers(selected, links=0)}
    assert found["N"].refusal is None
    assert selected_command(selected) is None
