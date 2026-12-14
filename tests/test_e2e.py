"""M8: the whole agent loop, scripted end to end through `main`.

init → bulk add with dependencies → next/start/done loop, where one verify fails first and then
passes once the "fix" lands → milestone closes → export plan. The fix is a marker file the verify
command checks for, standing in for the agent's code change.
"""

from pathlib import Path

from tests.helpers import Runner

TASKS_YAML = """
tasks:
  - key: core
    title: Core
    kind: milestone
    verify: raise SystemExit(0)
  - key: parser
    title: Parser
    parent: core
    priority: 1
    verify: raise SystemExit(0)
    acceptance: ["parses the sample file"]
  - key: printer
    title: Printer
    parent: core
    depends_on: [parser]
    verify: "import pathlib; raise SystemExit(0 if pathlib.Path('fixed.txt').exists() else 1)"
  - title: Changelog
    kind: chore
    depends_on: [printer]
"""


def _work_next(tp: Runner) -> str:
    """Take the next ready task, start it and return its id."""
    task_id = tp("--json", "next").data["id"]
    assert tp("start", task_id).code == 0
    return task_id


def test_the_agent_loop(tp: Runner, tmp_path: Path) -> None:
    assert tp("init").code == 0
    (tmp_path / "tasks.yaml").write_text(TASKS_YAML, encoding="utf-8")
    keys = tp("--json", "add", "--from-file", "tasks.yaml").data["keys"]
    assert keys == {"core": "M-0001", "parser": "T-0001", "printer": "T-0002"}

    assert _work_next(tp) == "T-0001"
    tp("note", "T-0001", "used a hand-written tokenizer")
    assert tp("done", "T-0001", "--commit", "1111111").code == 0

    assert _work_next(tp) == "T-0002"
    failed = tp("--json", "done", "T-0002")
    assert failed.code == 2
    assert failed.error["details"]["exit_code"] == 1
    assert tp("--json", "show", "T-0002").data["status"] == "doing"
    (tmp_path / "fixed.txt").write_text("fix\n", encoding="utf-8")
    assert tp("done", "T-0002").code == 0

    assert _work_next(tp) == "M-0001", "its children are closed, and M sorts before T on a tie"
    assert tp("--json", "done", "M-0001").data["status"] == "done"

    assert _work_next(tp) == "T-0003"
    assert tp("done", "T-0003").code == 0
    assert tp("next").code == 3

    status = tp("--json", "status").data
    assert status["counts"]["done"] == 4
    assert status["ready"] == 0
    assert tp("check").code == 0

    assert tp("export", "plan", "-o", "PLAN.md", "--no-timestamp").code == 0
    plan = (tmp_path / "PLAN.md").read_text(encoding="utf-8")
    assert "### M-0001 Core (2/2) — done" in plan
    assert "- [x] T-0002 Printer — done" in plan
    assert "## Open blockers" not in plan

    actions = [event["action"] for event in tp("--json", "log", "--task", "T-0002").data]
    assert actions == ["add", "start", "verify", "done"]
