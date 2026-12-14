"""The `require_parent = "all"` guard: next and start refuse, the hooks and the loop say why."""

import json
from datetime import UTC, datetime
from pathlib import Path

from taskplan.hooks import HookState, StopContext, session_brief, stop_decision
from taskplan.models import Task
from tests.helpers import Runner


def _mode(root: Path, mode: str) -> None:
    """Set the project's `require_parent` to `mode`."""
    config = root / ".plan" / "config.toml"
    lines = [
        line
        for line in config.read_text(encoding="utf-8").splitlines()
        if not line.startswith("require_parent")
    ]
    lines.append(f'require_parent = "{mode}"')
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _seed(tp: Runner) -> None:
    """Make orphan T-0001, then milestone M-0001 holding T-0002, all while the mode is off."""
    assert tp("add", "Orphan", "--verify", "raise SystemExit(0)").code == 0
    assert tp("add", "Core", "--kind", "milestone").code == 0
    assert tp("add", "Child", "--parent", "M-0001", "--verify", "raise SystemExit(0)").code == 0


def _tasks(*titles: str) -> dict[str, Task]:
    """Return open tasks T-0001.. with these titles."""
    when = datetime(2026, 1, 1, tzinfo=UTC)
    return {
        f"T-{n:04d}": Task(id=f"T-{n:04d}", title=title, created_at=when, updated_at=when)
        for n, title in enumerate(titles, start=1)
    }


def test_all_refuses_next_and_start_even_forced(tp: Runner, store_root: Path) -> None:
    _seed(tp)
    _mode(store_root, "all")
    refused = tp("--json", "next")
    assert refused.code == 1
    assert refused.error["code"] == "E_UNRECONCILED"
    assert refused.error["details"]["orphans"] == ["T-0001"]
    assert "reference/reconcile.md" in refused.error["details"]["hint"]
    forced = tp("--json", "start", "T-0002", "--force")
    assert forced.code == 1
    assert forced.error["code"] == "E_UNRECONCILED"


def test_new_does_not_guard(tp: Runner, store_root: Path) -> None:
    _seed(tp)
    _mode(store_root, "new")
    assert tp("next").code == 0


def test_a_doing_task_still_closes_under_the_guard(tp: Runner, store_root: Path) -> None:
    _seed(tp)
    assert tp("start", "T-0002").code == 0
    _mode(store_root, "all")
    assert tp("done", "T-0002").code == 0


def test_the_brief_says_reconcile_first() -> None:
    brief = session_brief(_tasks("A", "B"), orphans=["T-0001"])
    assert "### Reconcile first" in brief
    assert "1 open item(s) have no milestone: T-0001." in brief
    assert brief.index("### Reconcile first") < brief.index("### Next ready")


def test_the_brief_caps_the_orphan_ids_at_ten() -> None:
    ids = [f"T-{n:04d}" for n in range(1, 13)]
    brief = session_brief(_tasks(*ids), orphans=ids, limit=5000)
    assert "12 open item(s) have no milestone:" in brief
    assert "T-0010, …." in brief
    assert "T-0011" not in brief.split("### Next ready")[0]


def test_the_stop_hook_blocks_on_orphans_alone_then_gives_way() -> None:
    tasks: dict[str, Task] = {}
    first = stop_decision(
        tasks,
        context=StopContext(orphans=("T-0001",)),
        stop_hook_active=False,
        state=HookState(),
        max_blocks=2,
    )
    assert first.allow is False
    assert "1 open item(s) have no milestone; run tp plan reconcile" in first.message
    last = stop_decision(
        tasks,
        context=StopContext(orphans=("T-0001",)),
        stop_hook_active=True,
        state=HookState(consecutive_blocks=2),
        max_blocks=2,
    )
    assert last.allow is True


def test_reconciling_lifts_the_guard(tp: Runner, store_root: Path, tmp_path: Path) -> None:
    _seed(tp)
    _mode(store_root, "all")
    assert tp("next").code == 1
    moves = tmp_path / "moves.json"
    moves.write_text(json.dumps({"moves": {"T-0001": "M-0001"}}), encoding="utf-8")
    assert tp("reconcile", "--apply", str(moves)).code == 0
    assert tp("next").code == 0


def test_status_shows_the_guard_instead_of_a_next_task(tp: Runner, store_root: Path) -> None:
    _seed(tp)
    _mode(store_root, "all")
    shown = tp("--json", "status")
    assert shown.code == 0
    assert shown.data["next"] is None
    assert shown.data["unreconciled"] == ["T-0001"]
    human = tp("status")
    assert "reconcile first: 1 open item(s) have no milestone; run tp plan reconcile" in human.out
    assert "next:" not in human.out


def test_status_names_a_next_task_when_the_mode_does_not_guard(
    tp: Runner, store_root: Path
) -> None:
    _seed(tp)
    _mode(store_root, "new")
    shown = tp("--json", "status")
    assert shown.data["next"] == "T-0001"
    assert shown.data["unreconciled"] == []
