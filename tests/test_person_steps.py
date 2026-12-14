"""A person's task without steps: `has_steps`, the `no-steps` warning and where it is reported."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.models import Kind, Status, Task
from taskplan.person_steps import NO_STEPS, has_steps, missing_steps, needs_steps
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def _checkpoint(task_id: str, description: str = "", status: Status = Status.todo) -> Task:
    """Return a checkpoint with `description` and `status`."""
    return Task(
        id=task_id,
        title="Review",
        kind=Kind.checkpoint,
        status=status,
        description=description,
        created_at=STAMP,
        updated_at=STAMP,
    )


@pytest.mark.parametrize("heading", ["## Steps", "### Steps", "###### Steps"])
def test_a_steps_heading_counts(heading: str) -> None:
    assert has_steps(f"x\n\n{heading}\n1. do it\n")


@pytest.mark.parametrize(
    ("heading", "expected"),
    [("### Steps (10 min)", True), ("## steps:", True), ("### Stepsize", False)],
)
def test_a_heading_with_more_after_the_word_counts(heading: str, *, expected: bool) -> None:
    assert has_steps(f"{heading}\n1. x\n") is expected


def test_a_level_one_heading_does_not_count() -> None:
    assert not has_steps("# Steps\n1. x\n")


def test_a_heading_in_fenced_code_does_not_count() -> None:
    assert not has_steps("```md\n### Steps\n```\n")


def test_crlf_line_endings() -> None:
    assert has_steps("intro\r\n\r\n### Steps\r\n1. x\r\n")


def test_empty_description_has_no_steps() -> None:
    assert not has_steps("")


def test_only_open_checkpoints_need_steps() -> None:
    assert needs_steps(_checkpoint("C-0001"))
    assert not needs_steps(_checkpoint("C-0001", status=Status.done))
    assert not needs_steps(_checkpoint("C-0001", status=Status.cancelled))
    assert not needs_steps(_checkpoint("C-0001", "### Steps\n1. x\n"))
    task = Task(id="T-0001", title="Build", created_at=STAMP, updated_at=STAMP)
    assert not needs_steps(task)


def test_missing_steps_lists_problems_in_id_order() -> None:
    problems = missing_steps([_checkpoint("C-0010"), _checkpoint("C-0002")])
    assert [problem.code for problem in problems] == [NO_STEPS, NO_STEPS]
    assert [problem.target for problem in problems] == ["C-0002", "C-0010"]
    for problem in problems:
        assert problem.target in problem.message
        assert "### Steps" in problem.message


def test_check_warns_and_exits_zero(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Review", "--kind", "checkpoint")
    result = tp("--json", "check")
    assert result.code == 0
    assert result.data["problems"] == []
    warning = result.data["warnings"][0]
    assert (warning["code"], warning["target"]) == (NO_STEPS, "C-0001")


def test_check_text_mode_logs_the_warning(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Review", "--kind", "checkpoint")
    result = tp("--no-json", "check")
    assert result.code == 0
    assert NO_STEPS in result.err


def test_check_with_steps_has_no_warnings(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Review", "--kind", "checkpoint", "--desc", "### Steps\n1. x")
    assert "warnings" not in tp("--json", "check").data


def _add_dangling_dependency(root: Path, task_id: str) -> None:
    """Rewrite the store so `task_id` depends on a task that does not exist."""
    path = root / ".plan" / "tasks.jsonl"
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["id"] == task_id:
            record["depends_on"] = ["T-0099"]
        lines.append(json.dumps(record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_warnings_beside_problems(tp: Runner, store_root: Path) -> None:
    tp("add", "Review", "--kind", "checkpoint")
    tp("add", "Build")
    _add_dangling_dependency(store_root, "T-0001")
    result = tp("--json", "check")
    assert result.code == 1
    codes = [problem["code"] for problem in result.error["details"]["problems"]]
    assert codes == ["dangling-dep"]
    assert NO_STEPS in result.err


def test_add_warns_for_a_checkpoint_without_steps(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "add", "Review", "--kind", "checkpoint")
    assert result.code == 0
    assert result.data["id"] == "C-0001"
    assert result.data["warnings"][0]["code"] == NO_STEPS


def test_add_of_a_task_does_not_warn(tp: Runner, store_root: Path) -> None:
    del store_root
    assert "warnings" not in tp("--json", "add", "Build").data


def test_bulk_add_warns_per_checkpoint(tp: Runner, store_root: Path) -> None:
    plan = {
        "tasks": [
            {"title": "Review one", "kind": "checkpoint"},
            {"title": "Review two", "kind": "checkpoint", "description": "### Steps\n1. x"},
        ]
    }
    path = store_root / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    result = tp("--json", "add", "--from-file", str(path))
    assert result.code == 0
    warnings = [(item["code"], item["target"]) for item in result.data["warnings"]]
    assert warnings == [(NO_STEPS, "C-0001")]


def test_edit_warns_until_steps_are_written(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Review", "--kind", "checkpoint")
    titled = tp("--json", "edit", "C-0001", "--title", "Review it")
    assert titled.data["warnings"][0]["code"] == NO_STEPS
    stepped = tp("--json", "edit", "C-0001", "--desc", "### Steps\n1. x")
    assert "warnings" not in stepped.data


def test_show_renders_markdown(tp: Runner, store_root: Path) -> None:
    del store_root
    description = "### Steps\n1. Run:\n   ```bash\n   echo hi\n   ```\n"
    tp("add", "Review", "--kind", "checkpoint", "--desc", description)
    shown = tp("--no-json", "show", "C-0001")
    assert "Steps" in shown.out
    assert "echo hi" in shown.out
    assert "###" not in shown.out
    assert "```" not in shown.out
    assert tp("--json", "show", "C-0001").data["description"] == description


def test_show_keeps_link_urls(tp: Runner, store_root: Path) -> None:
    del store_root
    description = "### Steps\n1. Open [the console](https://console.example.com/admin)\n"
    tp("add", "Review", "--kind", "checkpoint", "--desc", description)
    assert "https://console.example.com/admin" in tp("--no-json", "show", "C-0001").out
