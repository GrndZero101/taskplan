"""Acknowledgements from add, edit, park, unpark, focus, unfocus, ask, answer, decide and attest.

Without `--full`, a command that changes a task writes its id, status and title, plus only what
the command itself produced, under the names it used before: never what the caller passed in.
With `--full` it writes exactly what 0.9.0 wrote. Human and `--quiet` output are the same either
way.
"""

from pathlib import Path
from typing import Any

import pytest

from taskplan.commands.args import task_ack, task_data, task_result
from taskplan.models import Status, Task
from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

pytestmark = pytest.mark.usefixtures("store_root")

OPTIONS = ("--option", "Stuck first: already built", "--option", "Yours first: re-order")
BULK = """
tasks:
  - key: auth
    title: Auth
    kind: milestone
  - key: session
    title: Session model
    parent: auth
  - title: Loose end
"""


def _stored(root: Path, task_id: str) -> Task:
    """Return the task `task_id` as the store holds it."""
    tasks = {task.id: task for task in Store.at(root).load_tasks()}
    return tasks[task_id]


def _ack(root: Path, task_id: str, **extras: object) -> dict[str, Any]:
    """Return the acknowledgement of `task_id` as the store holds it, with `extras`."""
    return task_ack(_stored(root, task_id), **extras)


def _question(root: Path, task_id: str, n: int) -> dict[str, Any]:
    """Return question `n` of `task_id` as its JSON object."""
    question = _stored(root, task_id).questions[n - 1]
    return question.model_dump(mode="json")


# --- the helper --------------------------------------------------------------------------------


def test_task_result_is_the_ack_or_the_whole_output() -> None:
    task = Task.model_validate({
        "id": "T-0001",
        "title": "Write the parser",
        "status": Status.doing,
        "created_at": "2026-12-01T09:00:00Z",
        "updated_at": "2026-12-01T09:00:00Z",
    })
    whole = {**task_data(task), "parked_dependents": []}
    assert task_result(task, whole, full=True) == whole
    ack = task_result(task, whole, full=False, parked_dependents=[], rework=None, unblocked=False)
    assert ack == {
        "id": "T-0001",
        "status": "doing",
        "title": "Write the parser",
        "unblocked": False,
    }


# --- add ---------------------------------------------------------------------------------------


def test_add_writes_an_ack(tp: Runner, store_root: Path) -> None:
    result = tp("--json", "add", "Write the parser", "--priority", "1", "--tag", "x", "--desc", "y")
    assert result.code == 0
    assert result.data == _ack(store_root, "T-0001")


def test_add_writes_the_parent_it_placed_the_task_under(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    assert tp("--json", "add", "Write the parser", "--parent", "M-0001").data == _ack(
        store_root, "T-0001", parent="M-0001"
    )
    inbox = tp("--json", "add", "Stray thought", "--inbox").data
    assert inbox["id"] == "T-0002"
    assert inbox["parent"] == _stored(store_root, "T-0002").parent
    assert set(inbox) == {"id", "status", "title", "parent"}


def test_add_keeps_its_warnings(tp: Runner, store_root: Path) -> None:
    data = tp("--json", "add", "Pick a vendor", "--owner", "human").data
    assert set(data) == {"id", "status", "title", "warnings"}
    assert data["warnings"][0]["code"] == "no-steps"
    assert data["id"] == _stored(store_root, "T-0001").id


def test_full_add_writes_the_whole_task(tp: Runner, store_root: Path) -> None:
    data = tp("--json", "add", "Write the parser", "--verify", OK_CMD, "--full").data
    assert data == task_data(_stored(store_root, "T-0001"))


def test_add_from_file_writes_an_ack_per_task_and_the_keys(tp: Runner, store_root: Path) -> None:
    bulk = store_root / "tasks.yaml"
    bulk.write_text(BULK, encoding="utf-8")
    data = tp("--json", "add", "--from-file", str(bulk)).data
    assert data == {
        "created": [
            _ack(store_root, "M-0001"),
            _ack(store_root, "T-0001", parent="M-0001"),
            _ack(store_root, "T-0002"),
        ],
        "keys": {"auth": "M-0001", "session": "T-0001"},
    }


def test_full_add_from_file_writes_whole_tasks(tp: Runner, store_root: Path) -> None:
    bulk = store_root / "tasks.yaml"
    bulk.write_text(BULK, encoding="utf-8")
    data = tp("--json", "add", "--from-file", str(bulk), "--full").data
    created = [
        task_data(_stored(store_root, task_id)) for task_id in ("M-0001", "T-0001", "T-0002")
    ]
    assert data == {"created": created, "keys": {"auth": "M-0001", "session": "T-0001"}}


# --- edit --------------------------------------------------------------------------------------


def test_edit_writes_an_ack(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    result = tp("--json", "edit", "T-0001", "--title", "Parse it", "--priority", "0", "--tag", "x")
    assert result.data == _ack(store_root, "T-0001")
    assert result.data["title"] == "Parse it"


def test_edit_keeps_its_warnings(tp: Runner) -> None:
    assert tp("add", "Pick a vendor").code == 0
    data = tp("--json", "edit", "T-0001", "--owner", "human").data
    assert set(data) == {"id", "status", "title", "warnings"}


def test_full_edit_writes_the_whole_task(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    data = tp("--json", "edit", "T-0001", "--tag", "core", "--full").data
    assert data == task_data(_stored(store_root, "T-0001"))


# --- park and unpark ---------------------------------------------------------------------------


def _chain(tp: Runner) -> None:
    """Add T-0001 and T-0002, which depends on it."""
    assert tp("add", "Base").code == 0
    assert tp("add", "On top", "--dep", "T-0001").code == 0


def test_park_writes_an_ack_and_what_it_parked_with_it(tp: Runner, store_root: Path) -> None:
    _chain(tp)
    data = tp("--json", "park", "T-0001", "--reason", "later", "--with-dependents").data
    assert data == _ack(store_root, "T-0001", parked_dependents=["T-0002"])


def test_park_alone_writes_only_the_ack(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Base").code == 0
    assert tp("--json", "park", "T-0001", "--reason", "later").data == _ack(store_root, "T-0001")


def test_unpark_writes_an_ack_and_what_it_unparked_with_it(tp: Runner, store_root: Path) -> None:
    _chain(tp)
    assert tp("park", "T-0001", "--reason", "later", "--with-dependents").code == 0
    data = tp("--json", "unpark", "T-0002", "--with-dependencies").data
    assert data == _ack(store_root, "T-0002", unparked_dependencies=["T-0001"])


def test_full_park_and_unpark_write_the_whole_task(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Base").code == 0
    parked = tp("--json", "park", "T-0001", "--reason", "later", "--full").data
    assert parked == task_data(_stored(store_root, "T-0001")) | {"parked_dependents": []}
    unparked = tp("--json", "unpark", "T-0001", "--full").data
    assert unparked == task_data(_stored(store_root, "T-0001")) | {"unparked_dependencies": []}


# --- focus and unfocus -------------------------------------------------------------------------


def test_focus_writes_an_ack_for_each_milestone_it_changed(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    assert tp("add", "Polish", "--kind", "milestone").code == 0
    data = tp("--json", "focus", "M-0001").data
    assert data == {"focused": [_ack(store_root, "M-0001")], "focus": ["M-0001"]}
    again = tp("--json", "focus", "M-0001", "M-0002").data
    assert again == {"focused": [_ack(store_root, "M-0002")], "focus": ["M-0001", "M-0002"]}


def test_unfocus_writes_an_ack_for_each_milestone_it_changed(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    assert tp("focus", "M-0001").code == 0
    data = tp("--json", "unfocus", "--all").data
    assert data == {"unfocused": [_ack(store_root, "M-0001")], "focus": []}


def test_full_focus_and_unfocus_write_the_ids(tp: Runner) -> None:
    assert tp("add", "Ship", "--kind", "milestone").code == 0
    assert tp("--json", "focus", "M-0001", "--full").data == {
        "focused": ["M-0001"],
        "focus": ["M-0001"],
    }
    assert tp("--json", "unfocus", "M-0001", "--full").data == {
        "unfocused": ["M-0001"],
        "focus": [],
    }


# --- ask, answer and decide --------------------------------------------------------------------


def test_ask_writes_an_ack_and_the_question_number(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    assert tp("--json", "ask", "T-0001", "Which rounding?").data == _ack(store_root, "T-0001", n=1)
    assert tp("--json", "ask", "T-0001", "And which locale?").data == _ack(
        store_root, "T-0001", n=2
    )


def test_a_blocking_ask_says_the_task_is_blocked(tp: Runner) -> None:
    assert tp("add", "Write the parser").code == 0
    data = tp("--json", "ask", "T-0001", "Which first?", *OPTIONS, "--blocking").data
    assert data["status"] == "blocked"
    assert data["n"] == 1


def test_full_ask_writes_the_question(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    data = tp("--json", "ask", "T-0001", "Which rounding?", "--full").data
    assert data == {"task": "T-0001", **_question(store_root, "T-0001", 1)}


def test_answer_writes_an_ack_and_whether_it_unblocked(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    assert tp("ask", "T-0001", "Which rounding?").code == 0
    data = tp("--json", "answer", "T-0001", "1", "half-even").data
    assert data == _ack(store_root, "T-0001", unblocked=False)


def test_full_answer_writes_the_question(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    assert tp("ask", "T-0001", "Which rounding?").code == 0
    data = tp("--json", "answer", "T-0001", "1", "half-even", "--full").data
    question = _question(store_root, "T-0001", 1)
    assert data == {"task": "T-0001", **question, "unblocked": False, "rework": None}


def test_decide_writes_an_ack_and_that_it_unblocked(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    assert tp("ask", "T-0001", "Which first?", *OPTIONS, "--blocking").code == 0
    data = tp("--json", "decide", "T-0001", "1", "b").data
    assert data == _ack(store_root, "T-0001", unblocked=True)
    assert data["status"] == "todo"


def test_decide_writes_the_rework_it_added(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Colours", "--verify", OK_CMD).code == 0
    assert tp("ask", "T-0001", "Which first?", *OPTIONS, "--recommend", "a").code == 0
    assert tp("start", "T-0001").code == 0
    assert tp("done", "T-0001").code == 0
    data = tp("--json", "decide", "T-0001", "1", "b").data
    assert data == _ack(store_root, "T-0001", unblocked=False, rework="T-0002")


def test_full_decide_writes_the_question(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Write the parser").code == 0
    assert tp("ask", "T-0001", "Which first?", *OPTIONS, "--blocking").code == 0
    data = tp("--json", "decide", "T-0001", "1", "b", "--full").data
    question = _question(store_root, "T-0001", 1)
    assert data == {"task": "T-0001", **question, "unblocked": True, "rework": None}


# --- attest ------------------------------------------------------------------------------------


def _doing_by_builder(tp: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    """Add T-0001 and start it as `builder`, then act as `verifier`."""
    monkeypatch.setenv("TP_ACTOR", "builder")
    assert tp("add", "Core step", "--verify", OK_CMD).code == 0
    assert tp("start", "T-0001").code == 0
    monkeypatch.setenv("TP_ACTOR", "verifier")


def test_attest_writes_an_ack(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _doing_by_builder(tp, monkeypatch)
    data = tp("--json", "attest", "T-0001", "--role", "review", "--result", "pass").data
    assert data == _ack(store_root, "T-0001")
    assert data["status"] == "doing"


def test_full_attest_writes_the_whole_task(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _doing_by_builder(tp, monkeypatch)
    data = tp("--json", "attest", "T-0001", "--role", "review", "--result", "pass", "--full").data
    assert data == task_data(_stored(store_root, "T-0001"))
    assert data["attestations"][0]["role"] == "review"


# --- what does not change ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", [(), ("--quiet",)])
def test_human_and_quiet_output_are_the_same_either_way(tp: Runner, mode: tuple[str, ...]) -> None:
    assert tp("add", "Write the parser").code == 0
    edit = ("--no-json", *mode, "edit", "T-0001", "--priority", "1")
    assert tp(*edit).out == tp(*edit, "--full").out
    assert tp("--no-json", *mode, "add", "Second").out.strip().endswith("T-0002")
    assert tp("--no-json", *mode, "add", "Third", "--full").out.strip().endswith("T-0003")
