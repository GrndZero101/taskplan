"""Output budgets: hold 0.10.0's saving in stdout characters, so it cannot erode unnoticed.

Every figure is the number of characters a command writes to stdout in JSON mode, and every
budget is a named constant below. `--full` prints exactly what 0.9.0 printed, so it is the "before"
for each comparison.

Each store lives in a directory of its own, and a `_Plan` runs `tp` from inside it, as an agent in
that checkout would: aimed at with `--root`, every envelope would also carry a `target` naming the
directory, which an agent's loop never pays for and whose length depends on the temp path.

Flow: `_build_store` makes a store of realistic size — `tp init`, a spec the refs point into, one
`tp task add --from-file` (from `_bulk_items`: a milestone and its tasks, each with a description of a
few hundred characters, three acceptance criteria, two refs and a verify command), then two
`tp task note`s per task. `_loop` runs the agent's loop (`next --start`, `note`, `verify`, `done`) on one
such store and measures each step; the loop test runs it lean on one store and with `--full` on an
identically built twin. The list test closes most of a large store and measures `tp task list`. The
acknowledgement tests run each write command on a fresh store and search its whole `data` for a
member that only a task's body holds.
"""

import dataclasses
import json
from pathlib import Path

import pytest

from tests.helpers import OK_CMD, Result, Runner

# The lean loop writes at most this share of what the same loop writes with `--full`.
LOOP_SHARE_BUDGET = 0.40
# `tp --json task list` over LIST_TASKS tasks, LIST_OPEN of them open, writes at most this many.
LIST_BUDGET_CHARS = 4_000
LIST_TASKS = 100
LIST_OPEN = 20
# Tasks under the milestone in each store the loop runs on, so `done` has a next task to name.
LOOP_TASKS = 5
# The members of a task's body that no acknowledgement may carry.
NEVER_IN_ACK = frozenset({"description", "acceptance", "notes"})

SPEC = """# Sessions

## Cookies

Every request reads the session cookie; a refresh keeps its path and flags.

## Refresh

A refresh within five minutes of expiry; a failed refresh keeps the old cookie.
"""
REFS = ["docs/sessions.md#cookies", "docs/sessions.md#refresh"]
DESCRIPTION = (
    "Read the session cookie on every request, refresh it when it is within five minutes of "
    "expiry, and write the refreshed cookie back with the same path, domain and flags. A refresh "
    "that fails logs the reason at warning level and leaves the old cookie in place, so a flaky "
    "identity provider never signs a user out in the middle of a session. Case {n} of the work."
)
ACCEPTANCE = (
    "Case {n}: a cookie within five minutes of expiry is refreshed on the next request",
    "Case {n}: a failed refresh keeps the old cookie and logs a warning naming the reason",
    "Case {n}: the refreshed cookie keeps the original path, domain, Secure and HttpOnly flags",
)
NOTES = (
    "Case {n}: the identity provider rate-limits refreshes to one a minute; back off on 429.",
    "Case {n}: tried refreshing in the response hook first; too late for streamed bodies.",
)
LOOP_NOTE = "Refreshed in the request hook instead; streamed bodies now see the new cookie."
TITLE = "Refresh the session cookie, case {n:03d}"


@dataclasses.dataclass(frozen=True)
class _Plan:
    """A store in a directory of its own, and the `tp` that runs inside it."""

    tp: Runner
    root: Path
    monkeypatch: pytest.MonkeyPatch

    def run(self, *args: str) -> Result:
        """Run `tp --json ARGS...` from the store's root and return what it wrote."""
        self.monkeypatch.chdir(self.root)
        return self.tp("--json", *args)


def _task_id(n: int) -> str:
    """Return the id of the `n`th task a fresh store numbers."""
    return f"T-{n:04d}"


def _bulk_task(n: int) -> dict[str, object]:
    """Return the bulk-file entry of task `n`: realistic size, under the milestone."""
    criteria = [criterion.format(n=n) for criterion in ACCEPTANCE]
    return {
        "title": TITLE.format(n=n),
        "parent": "sessions",
        "description": DESCRIPTION.format(n=n),
        "acceptance": criteria,
        "refs": REFS,
        "verify": OK_CMD,
        "tags": ["sessions"],
    }


def _bulk_items(count: int) -> list[dict[str, object]]:
    """Return a milestone and `count` tasks under it, as `tp task add --from-file` reads them."""
    milestone: dict[str, object] = {
        "key": "sessions",
        "title": "Sessions that survive a flaky identity provider",
        "kind": "milestone",
        "description": "Keep a user signed in while the identity provider misbehaves.",
    }
    items = [milestone]
    for n in range(1, count + 1):
        items.append(_bulk_task(n))
    return items


def _build_store(plan: _Plan, count: int, noted: int | None = None) -> None:
    """Make a store at `plan.root` with M-0001 and `count` realistic tasks under it.

    The first `noted` tasks (all of them by default) get two notes each.
    """
    spec = plan.root / "docs" / "sessions.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(SPEC, encoding="utf-8")
    assert plan.run("init").code == 0
    bulk = plan.root / "tasks.json"
    bulk.write_text(json.dumps({"tasks": _bulk_items(count)}), encoding="utf-8")
    assert plan.run("add", "--from-file", str(bulk)).code == 0
    last_noted = count if noted is None else noted
    for n in range(1, last_noted + 1):
        for note in NOTES:
            assert plan.run("note", _task_id(n), note.format(n=n)).code == 0


def _loop(plan: _Plan, *mode: str) -> dict[str, int]:
    """Run one task loop on `plan` and return the stdout characters each step wrote."""
    claimed = plan.run(*mode, "next", "--start")
    assert claimed.code == 0, claimed.out
    task_id = claimed.data["id"]
    sizes = {"next --start": len(claimed.out)}
    steps = {
        "note": ("note", task_id, LOOP_NOTE),
        "verify": ("verify", task_id),
        "done": ("done", task_id),
    }
    for name, args in steps.items():
        result = plan.run(*mode, *args)
        assert result.code == 0, result.out
        sizes[name] = len(result.out)
    return sizes


def _members(data: object) -> set[str]:
    """Return every mapping key anywhere in `data`, however deeply nested."""
    found: set[str] = set()
    pending: list[object] = [data]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            found.update(str(key) for key in item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return found


def _assert_no_body(result: Result) -> None:
    """Fail unless `result` succeeded and its data holds no member of a task's body."""
    assert result.code == 0, result.out
    leaked = _members(result.data) & NEVER_IN_ACK
    assert not leaked, f"{sorted(leaked)} in {result.out}"


@pytest.fixture(autouse=True)
def _no_tty_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the terminal check off, so `approve`, `cancel` and `reopen` act as a person."""
    monkeypatch.setenv("TP_APPROVE_REQUIRES_TTY", "false")


# --- the loop ----------------------------------------------------------------------------------


def test_the_lean_loop_writes_at_most_its_share_of_the_full_loop(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lean_plan = _Plan(tp, tmp_path / "lean", monkeypatch)
    full_plan = _Plan(tp, tmp_path / "full", monkeypatch)
    _build_store(lean_plan, LOOP_TASKS)
    _build_store(full_plan, LOOP_TASKS)
    lean = _loop(lean_plan)
    full = _loop(full_plan, "--full")
    lean_total = sum(lean.values())
    full_total = sum(full.values())
    assert lean_total <= LOOP_SHARE_BUDGET * full_total, {"lean": lean, "full": full}


# --- the list ----------------------------------------------------------------------------------


def test_list_of_the_open_tasks_is_within_its_budget(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _Plan(tp, tmp_path / "large", monkeypatch)
    # Only the open tasks, the ones listed, get notes: the closed ones' would only cost time.
    _build_store(plan, LIST_TASKS, noted=LIST_OPEN)
    for n in range(LIST_OPEN + 1, LIST_TASKS + 1):
        assert plan.run("cancel", _task_id(n), "--reason", "folded into case 1").code == 0
    result = plan.run("list")
    rows = result.data
    task_rows = [row for row in rows if row["kind"] == "task"]
    assert len(task_rows) == LIST_OPEN
    assert len(result.out) <= LIST_BUDGET_CHARS, len(result.out)


# --- the acknowledgements ----------------------------------------------------------------------


@pytest.fixture
def rich(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Plan:
    """Return a realistic store: M-0001, three full tasks with notes, and checkpoint C-0001."""
    plan = _Plan(tp, tmp_path / "rich", monkeypatch)
    _build_store(plan, 3)
    checkpoint = ["add", "Review the session refresh", "--kind", "checkpoint", "--verify", OK_CMD]
    checkpoint += ["--desc", DESCRIPTION.format(n=0), "--accept", ACCEPTANCE[0].format(n=0)]
    assert plan.run(*checkpoint, "--parent", "M-0001").code == 0
    assert plan.run("note", "C-0001", NOTES[0].format(n=0)).code == 0
    return plan


START = ("start", "T-0001")
BLOCK = ("block", "T-0001", "--reason", "waiting on the identity provider's sandbox")
CLOSE = ("done", "T-0001", "--force-start")
PARK = ("park", "T-0003", "--reason", "after the launch")
FOCUS = ("focus", "M-0001")
ASK = ("ask", "T-0001", "Should a refresh within the last minute be skipped?")
DECISION = (
    *("ask", "T-0001", "Which comes first?", "--blocking"),
    *("--option", "Refresh first: already built", "--option", "Logging first: re-order"),
)
NEW_TASK = (
    *("add", "Refresh the session cookie, case 999", "--parent", "M-0001"),
    *("--desc", DESCRIPTION.format(n=999), "--verify", OK_CMD),
    *("--accept", ACCEPTANCE[0].format(n=999), "--accept", ACCEPTANCE[1].format(n=999)),
    *("--ref", REFS[0], "--ref", REFS[1]),
)
EDIT = (
    *("edit", "T-0001", "--desc", DESCRIPTION.format(n=1000), "--priority", "1"),
    *("--add-accept", ACCEPTANCE[2].format(n=1000), "--add-ref", "docs/sessions.md"),
)

# Each write command: what runs first, then the command whose acknowledgement is checked.
ACK_CASES: dict[str, tuple[tuple[tuple[str, ...], ...], tuple[str, ...]]] = {
    "start": ((), START),
    "done": ((START,), ("done", "T-0001")),
    "approve": ((), ("approve", "C-0001", "--note", "read the review page")),
    "verify": ((START,), ("verify", "T-0001")),
    "block": ((START,), BLOCK),
    "unblock": ((BLOCK,), ("unblock", "T-0001")),
    "cancel": ((), ("cancel", "T-0001", "--reason", "folded into case 2")),
    "reopen": ((CLOSE,), ("reopen", "T-0001", "--reason", "a regression on expiry")),
    "note": ((), ("note", "T-0001", LOOP_NOTE)),
    "add": ((), NEW_TASK),
    "edit": ((), EDIT),
    "park": ((), PARK),
    "unpark": ((PARK,), ("unpark", "T-0003")),
    "ask": ((), ASK),
    "answer": ((ASK,), ("answer", "T-0001", "1", "No: refresh whenever it is due.")),
    "decide": ((DECISION,), ("decide", "T-0001", "1", "b")),
    "focus": ((), FOCUS),
    "unfocus": ((FOCUS,), ("unfocus", "M-0001")),
}


@pytest.mark.parametrize("command", list(ACK_CASES))
def test_no_acknowledgement_holds_a_task_body(rich: _Plan, command: str) -> None:
    setup, args = ACK_CASES[command]
    for step in setup:
        assert rich.run(*step).code == 0
    _assert_no_body(rich.run(*args))


def test_bulk_add_acknowledges_each_task_without_its_body(rich: _Plan) -> None:
    bulk = rich.root / "more.json"
    items = [_bulk_task(n) for n in range(10, 13)]
    for item in items:
        item["parent"] = "M-0001"
    bulk.write_text(json.dumps({"tasks": items}), encoding="utf-8")
    result = rich.run("add", "--from-file", str(bulk))
    _assert_no_body(result)
    assert len(result.data["created"]) == len(items)


def test_attest_acknowledges_without_the_task_body(
    rich: _Plan, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_ACTOR", "builder")
    assert rich.run(*START).code == 0
    monkeypatch.setenv("TP_ACTOR", "verifier")
    _assert_no_body(rich.run("attest", "T-0001", "--role", "review", "--result", "pass"))


def test_the_store_the_checks_run_on_carries_every_body_member(rich: _Plan) -> None:
    whole = rich.run("--full", "show", "T-0001").data
    assert _members(whole) >= NEVER_IN_ACK
    assert len(whole["notes"]) == len(NOTES)
    assert len(whole["refs"]) == len(REFS)
