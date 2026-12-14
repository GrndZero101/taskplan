"""`tp task show --blind` and `tp store export task --blind`: a task's ask, without the builder's reasoning."""

from pathlib import Path

import pytest

from tests.helpers import BAD_CMD, OK_CMD, Runner

HIDDEN_KEYS = {"notes", "files", "last_verify", "commit", "branch", "approval"}


@pytest.fixture
def worked_task(tp: Runner, store_root: Path) -> str:
    """Return a task with everything a builder leaves behind: notes, files, a verify, a commit."""
    del store_root
    tp("doc", "new", "Design", "--kind", "spec")
    tp(
        "add",
        "Match lots",
        "--desc",
        "Match sales to purchases.",
        "--accept",
        "oldest lot first",
        "--verify",
        BAD_CMD,
        "--ref",
        "docs/design.md#fifo",
        "--doc",
        "D-0001",
    )
    tp("start", "T-0001")
    tp("note", "T-0001", "builder thinks the rounding is fine")
    tp("edit", "T-0001", "--add-file", "src/match.py")
    tp("done", "T-0001")
    tp("edit", "T-0001", "--verify", OK_CMD)
    tp("done", "T-0001", "--commit", "abc1234")
    return "T-0001"


def test_blind_json_has_only_the_ask(tp: Runner, worked_task: str) -> None:
    result = tp("--json", "show", worked_task, "--blind")
    assert result.code == 0
    data = result.data
    assert not HIDDEN_KEYS & set(data)
    assert data == {
        "id": "T-0001",
        "title": "Match lots",
        "description": "Match sales to purchases.",
        "acceptance": ["oldest lot first"],
        "verify": OK_CMD,
        "refs": ["docs/design.md#fifo"],
        "docs": [{"id": "D-0001", "title": "Design", "path": ".plan/docs/D-0001-design.md"}],
    }
    full = tp("--json", "show", worked_task).data
    assert HIDDEN_KEYS - {"branch", "approval"} <= set(full)


def test_blind_text_and_export_leave_out_the_reasoning(tp: Runner, worked_task: str) -> None:
    for args in (["show", worked_task, "--blind"], ["export", "task", worked_task, "--blind"]):
        text = tp("--no-json", *args).out
        assert "## Acceptance criteria\n\n- [ ] oldest lot first" in text
        assert "docs/design.md#fifo" in text
        assert "D-0001 Design" in text
        assert "rounding" not in text
        assert "src/match.py" not in text
        assert "abc1234" not in text
        assert "boom" not in text


def test_blind_show_of_a_missing_task_is_not_found(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "show", "T-0042", "--blind")
    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"
