"""One precondition check serves `tp task done`, `tp task approve` and `tp task unblock` and the TUI's keys.

The parity cases run the real `tp` command, never `actions`, which asks the same precondition
first: a wrong refusal there would agree with itself.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan.errors import TpError
from taskplan.models import Task
from taskplan.preconditions import (
    approve_refusal,
    done_refusal,
    raise_refusal,
    unblock_refusal,
)
from taskplan.store import Store
from taskplan.waits import WaitReader, WaitState, unsatisfied
from tests.helpers import Runner

STAMP = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _by_id(*tasks: Task) -> dict[str, Task]:
    """Return `tasks` by id."""
    return {one.id: one for one in tasks}


def test_done_refuses_a_checkpoint() -> None:
    checkpoint = _task("C-0001", kind="checkpoint")
    found = done_refusal(checkpoint, _by_id(checkpoint), {})
    assert found is not None
    assert found.code == "E_TRANSITION"


def test_done_refuses_a_closed_task() -> None:
    closed = _task("T-0001", status="done")
    found = done_refusal(closed, _by_id(closed), {})
    assert found is not None
    assert found.code == "E_TRANSITION"


def test_done_refuses_open_dependency() -> None:
    dep = _task("T-0001")
    mine = _task("T-0002", owner="human", depends_on=["T-0001"])
    found = done_refusal(mine, _by_id(dep, mine), {})
    assert found is not None
    assert found.code == "E_DEPS_NOT_DONE"
    assert found.details["pending"] == ["T-0001"]


def test_done_refuses_open_children() -> None:
    stage = _task("M-0001", kind="milestone")
    child = _task("T-0001", parent="M-0001")
    found = done_refusal(stage, _by_id(stage, child), {})
    assert found is not None
    assert found.code == "E_CHILDREN_OPEN"


def test_done_refuses_unmet_wait() -> None:
    mine = _task("T-0002", owner="human", waits_on=["api:T-0009"])
    wait = WaitState("api:T-0009", "api", "T-0009", "open", "todo")
    found = done_refusal(mine, _by_id(mine), {"T-0002": [wait]})
    assert found is not None
    assert found.code == "E_DEPS_NOT_DONE"
    assert found.message.startswith("T-0002 waits on")


def test_done_allows_human_todo_with_deps_done() -> None:
    dep = _task("T-0001", status="done")
    mine = _task("T-0002", owner="human", depends_on=["T-0001"])
    assert done_refusal(mine, _by_id(dep, mine), {}) is None


def test_approve_allows_open_checkpoint_with_deps_done() -> None:
    dep = _task("T-0001", status="done")
    checkpoint = _task("C-0001", kind="checkpoint", depends_on=["T-0001"])
    assert approve_refusal(checkpoint, _by_id(dep, checkpoint), {}) is None


def test_approve_refuses_non_checkpoint() -> None:
    plain = _task("T-0001")
    found = approve_refusal(plain, _by_id(plain), {})
    assert found is not None
    assert found.code == "E_TRANSITION"


def test_unblock_refuses_unblocked() -> None:
    found = unblock_refusal(_task("T-0001"))
    assert found is not None
    assert found.code == "E_TRANSITION"
    assert unblock_refusal(_task("T-0002", status="blocked", blocked_reason="x")) is None


def test_raise_refusal_raises_only_an_error() -> None:
    raise_refusal(None)
    found = unblock_refusal(_task("T-0001"))
    with pytest.raises(TpError):
        raise_refusal(found)


def _add(tp: Runner, *args: str) -> str:
    """Add a task with no verify command and return its id."""
    return tp("--json", "add", *args).data["id"]


def _checkpoint(tp: Runner) -> tuple[str, str]:
    return "done", _add(tp, "Review", "--kind", "checkpoint")


def _closed(tp: Runner) -> tuple[str, str]:
    tid = _add(tp, "Old", "--owner", "human")
    assert tp("done", tid, "--force-start", "--skip-verify", "--reason", "x").code == 0
    return "done", tid


def _open_dep(tp: Runner) -> tuple[str, str]:
    dep = _add(tp, "Dep")
    return "done", _add(tp, "Mine", "--owner", "human", "--dep", dep)


def _human_todo(tp: Runner) -> tuple[str, str]:
    return "done", _add(tp, "Mine", "--owner", "human")


def _open_checkpoint(tp: Runner) -> tuple[str, str]:
    return "approve", _add(tp, "Review", "--kind", "checkpoint")


def _plain_approve(tp: Runner) -> tuple[str, str]:
    return "approve", _add(tp, "Plain")


def _waiting(tp: Runner) -> tuple[str, str]:
    tid = _add(tp, "Mine", "--owner", "human")
    with Store.at(Path.cwd()).transaction("test") as tx:
        tx.replace(tx.get(tid).updated({"waits_on": ["api:T-0009"]}), "wait")
    return "done", tid


def _open_children(tp: Runner) -> tuple[str, str]:
    stage = _add(tp, "Stage", "--kind", "milestone")
    _add(tp, "Child", "--parent", stage)
    return "done", stage


def _blocked(tp: Runner) -> tuple[str, str]:
    tid = _add(tp, "Mine", "--owner", "human")
    assert tp("block", tid, "--reason", "waiting on legal").code == 0
    return "done", tid


def _doing(tp: Runner) -> tuple[str, str]:
    tid = _add(tp, "Mine", "--owner", "human")
    assert tp("start", tid).code == 0
    return "done", tid


def _cli_refusal(tp: Runner, action: str, tid: str) -> str | None:
    """Run the real `tp` command; return the code it refused with, or None when it succeeded."""
    argv = ["approve", tid] if action == "approve" else ["done", tid, "--force-start"]
    result = tp("--json", *argv)
    if result.code == 0:
        return None
    return str(result.error["code"])


@pytest.mark.parametrize(
    "setup",
    [
        _checkpoint,
        _closed,
        _open_dep,
        _human_todo,
        _waiting,
        _open_checkpoint,
        _plain_approve,
        _open_children,
        _blocked,
        _doing,
    ],
)
def test_refusal_matches_the_cli(
    setup: Callable[[Runner], tuple[str, str]],
    tp: Runner,
    store_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")
    action, tid = setup(tp)
    loaded = Store.at(store_root).load_tasks()
    tasks = _by_id(*loaded)
    refusal = approve_refusal if action == "approve" else done_refusal
    found = refusal(tasks[tid], tasks, unsatisfied(loaded, WaitReader()))
    assert (found.code if found else None) == _cli_refusal(tp, action, tid)


def test_the_cli_refuses_an_unsatisfied_wait(tp: Runner, store_root: Path) -> None:
    _, tid = _waiting(tp)
    assert _cli_refusal(tp, "done", tid) == "E_DEPS_NOT_DONE"
    tasks = _by_id(*Store.at(store_root).load_tasks())
    found = done_refusal(tasks[tid], tasks, unsatisfied(tasks.values(), WaitReader()))
    assert found is not None
    assert found.message.startswith(f"{tid} waits on")
