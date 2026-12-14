"""`tp question decisions`, and decisions in show, questions, status, mine and the session brief."""

from datetime import UTC, datetime
from pathlib import Path

from taskplan.hooks import session_brief
from taskplan.models import Task
from tests.helpers import OK_CMD, Runner

STAMP = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
OPTIONS = ("--option", "Stuck first: already built", "--option", "Yours first: re-order")


def _add(tp: Runner, title: str, *args: str) -> str:
    """Add a task and return its id."""
    return tp("--json", "add", title, "--verify", OK_CMD, *args).data["id"]


def _ask(tp: Runner, task_id: str, *args: str) -> None:
    """Record a decision on `task_id`, recommending a unless `args` says otherwise."""
    extra = args or ("--recommend", "a")
    assert tp("ask", task_id, f"Which first on {task_id}?", *OPTIONS, *extra).code == 0


def test_the_feed_puts_blocking_first_then_what_frees_most(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    lone = _add(tp, "Lone")
    root = _add(tp, "Root")
    _add(tp, "Waiter", "--dep", root)
    blocked = _add(tp, "Blocked")
    _ask(tp, lone)
    _ask(tp, root)
    _ask(tp, blocked, "--blocking")
    data = tp("--json", "decisions").data
    assert [entry["id"] for entry in data] == [blocked, root, lone]
    first = data[0]
    assert first["mode"] == "blocking"
    assert first["state"] == "waiting"
    assert first["options"][0] == {"key": "a", "label": "Stuck first", "cost": "already built"}
    assert data[1]["frees"] == 1


def test_the_feed_leaves_out_what_no_longer_waits_unless_all(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    one = _add(tp, "One")
    _ask(tp, one)
    _ask(tp, one)
    assert tp("decide", one, "1", "b").code == 0
    assert tp("decide", one, "2", "--agent").code == 0
    assert tp("--json", "decisions").data == []
    every = tp("--json", "decisions", "--all").data
    assert [(entry["n"], entry["state"]) for entry in every] == [(1, "settled"), (2, "delegated")]


def test_a_done_items_entry_carries_its_commit(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    one = _add(tp, "One")
    _ask(tp, one)
    assert tp("start", one).code == 0
    assert tp("done", one, "--commit", "abc1234").code == 0
    entry = tp("--json", "decisions").data[0]
    assert (entry["status"], entry["commit"]) == ("done", "abc1234")


def test_the_feed_reads_for_a_person(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    assert "No decisions wait on you." in tp("decisions").out
    one = _add(tp, "One")
    _ask(tp, one)
    out = tp("decisions").out
    assert "Which first on T-0001?" in out
    assert "a) Stuck first — already built" in out
    assert "recommended" in out
    assert "tp question decide T-0001 1 a|b | --recommended | --agent" in out


def _register(tp: Runner, root: Path, name: str, prefix: str) -> None:
    """Create a store at `root` registered as `name`."""
    root.mkdir(parents=True)
    args = ["init", "--root", str(root), "--prefix", prefix, "--register", name]
    assert tp(*args).code == 0


def test_the_feed_across_projects(tp: Runner, tmp_path: Path) -> None:
    _register(tp, tmp_path / "home", "home", "T")
    _register(tp, tmp_path / "api", "api", "B")
    for project in ("home", "api"):
        task_id = tp("--json", "--project", project, "add", "One").data["id"]
        assert tp("--project", project, "ask", task_id, "Which?", *OPTIONS, "--blocking").code == 0
    data = tp("--json", "decisions", "--all-projects").data
    assert [entry["id"] for entry in data] == ["api:B-0001", "home:T-0001"]


def test_show_marks_the_recommended_option_and_the_choice(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    one = _add(tp, "One")
    _ask(tp, one)
    assert "a) Stuck first — already built  [recommended]" in tp("show", one).out
    assert tp("decide", one, "1", "b").code == 0
    out = tp("show", one).out
    assert "b) Yours first — re-order  [chosen]" in out
    assert "— b: Yours first" in out


def test_questions_marks_decisions(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    one = _add(tp, "One")
    _ask(tp, one)
    _ask(tp, one)
    assert tp("decide", one, "2", "--agent").code == 0
    rows = tp("--json", "questions", "--open").data
    assert [row["decision"] for row in rows] == ["waiting", "delegated"]
    out = tp("questions").out
    assert "(with the agent)" in out


def test_status_and_mine_count_waiting_decisions(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    one = _add(tp, "One")
    _ask(tp, one)
    _ask(tp, _add(tp, "Two"), "--blocking")
    status = tp("--json", "status").data
    assert (status["decisions_waiting"], status["decisions_blocking"]) == (2, 1)
    assert "decisions: 2 waiting (1 blocking)" in tp("status").out
    assert tp("--json", "mine").data["decisions_waiting"] == 2
    assert "2 decisions waiting (1 blocking): tp question decisions" in tp("mine").out


def _task(task_id: str, **fields: object) -> Task:
    """Return a task with `fields`."""
    data: dict[str, object] = {"id": task_id, "title": task_id, "created_at": STAMP}
    data["updated_at"] = STAMP
    data.update(fields)
    return Task.model_validate(data)


def _stored(mode: str) -> dict[str, object]:
    """Return a stored decision in `mode`."""
    return {
        "n": 1,
        "ts": STAMP,
        "actor": "claude",
        "text": "Which first?",
        "options": [{"key": "a", "label": "A"}, {"key": "b", "label": "B"}],
        "recommended": "a",
        "mode": mode,
    }


def test_the_brief_names_blocking_decisions() -> None:
    quiet = session_brief({"T-0001": _task("T-0001")})
    assert "### Decisions" not in quiet
    tasks = {
        "T-0001": _task("T-0001", questions=[_stored("blocking")]),
        "T-0002": _task("T-0002", questions=[_stored("provisional")]),
    }
    brief = session_brief(tasks)
    assert "### Decisions" in brief
    assert "2 waiting on the owner: `tp question decisions`." in brief
    assert "- blocking: T-0001 #1 Which first?" in brief
    assert "T-0002 #1" not in brief
