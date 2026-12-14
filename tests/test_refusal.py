"""A refusal over unfinished dependencies names the frontier the whole chain waits on."""

import functools
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.models import Status, Task
from taskplan.refusal import deps_refusal
from taskplan.remote import Committed, Unavailable
from taskplan.waits import WaitReader
from tests.helpers import Runner

STAMP = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
FRONTIER = "T-0003 waits on C-0001, C-0002 (yours, ready now) and T-0001, T-0002 (agent)"


@pytest.fixture(autouse=True)
def _json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report every command as JSON, and let `tp task approve` run without a terminal."""
    monkeypatch.setenv("TP_JSON", "1")
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")


def _chain(tp: Runner) -> None:
    """Add the spec's shape: T-0003 waits on two checkpoints and two agent tasks; C-0003 on it."""
    for title in ("Build", "Test"):
        assert tp("add", title).code == 0
    for title in ("H1", "H2"):
        assert tp("add", title, "--kind", "checkpoint").code == 0
    deps = ["--dep", "C-0001", "--dep", "C-0002", "--dep", "T-0001", "--dep", "T-0002"]
    assert tp("add", "Integrate", *deps).code == 0
    assert tp("add", "Review", "--kind", "checkpoint", "--dep", "T-0003").code == 0


def test_approve_refusal_names_the_frontier(tp: Runner, store_root: Path) -> None:
    del store_root
    _chain(tp)
    error = tp("approve", "C-0003").error
    assert error["code"] == "E_DEPS_NOT_DONE"
    assert FRONTIER in error["details"]["hint"]
    assert error["details"]["frontier"]["yours"] == ["C-0001", "C-0002"]
    assert error["details"]["frontier"]["agent"] == ["T-0001", "T-0002"]


def test_start_refusal_names_the_frontier(tp: Runner, store_root: Path) -> None:
    del store_root
    _chain(tp)
    error = tp("start", "T-0003").error
    assert (
        "C-0001, C-0002 (yours, ready now) and T-0001, T-0002 (agent)" in error["details"]["hint"]
    )
    assert error["details"]["hint"].endswith("or pass --force")


def test_done_refusal_names_the_frontier(tp: Runner, store_root: Path) -> None:
    del store_root
    _chain(tp)
    error = tp("done", "T-0003", "--force-start", "--skip-verify", "--reason", "x").error
    assert error["code"] == "E_DEPS_NOT_DONE"
    assert error["details"]["frontier"]["yours"] == ["C-0001", "C-0002"]


def test_cancelled_fix_stays_first(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Old")
    tp("add", "Ready")
    tp("add", "Next", "--dep", "T-0001", "--dep", "T-0002")
    tp("cancel", "T-0001", "--reason", "dropped")
    hint = tp("start", "T-0003").error["details"]["hint"]
    assert hint.startswith("T-0001 cancelled: `tp task edit T-0003 --rm-dep T-0001`")
    assert "T-0002 (agent)" in hint


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _api_doing(root: Path, name: str) -> Committed | Unavailable:
    """Return project `name` as api with T-0012 still doing on its main_ref."""
    del name
    return Committed("api", root, "main", "public", {"T-0012": Status.doing})


def test_held_task_in_frontier(tmp_path: Path) -> None:
    held = _task("T-0001", waits_on=["api:T-0012"])
    task = _task("T-0002", depends_on=["T-0001"])
    tasks = {"T-0001": held, "T-0002": task}
    error = deps_refusal(
        task,
        ["T-0001"],
        tasks,
        "finish them",
        reader=WaitReader(functools.partial(_api_doing, tmp_path)),
    )
    assert error.details["frontier"]["held"] == ["T-0001"]
    assert "T-0001 (waits on api:T-0012)" in (error.hint or "")
