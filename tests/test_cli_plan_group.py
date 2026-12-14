"""`tp plan` groups focus, unfocus, park, unpark, reconcile and unlock; the old names are aliases."""

from pathlib import Path

from typer.main import get_group

from taskplan.aliases import Move, moves
from taskplan.cli import app
from tests.helpers import OK_CMD, Runner

PLAN_MOVES = [
    Move("focus", "plan focus"),
    Move("unfocus", "plan unfocus"),
    Move("park", "plan park"),
    Move("unpark", "plan unpark"),
    Move("reconcile", "plan reconcile"),
    Move("unlock", "plan unlock"),
]


def test_the_old_names_are_aliases_of_the_plan_group() -> None:
    found = moves(get_group(app))
    for move in PLAN_MOVES:
        assert move in found


def test_a_milestone_is_focused_and_unfocused_under_the_new_forms(
    tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Launch", "--kind", "milestone")
    assert tp("plan", "focus", "M-0001").code == 0
    assert tp("--json", "show", "M-0001").data["focus"] is True
    assert tp("plan", "unfocus", "--all").code == 0
    assert "focus" not in tp("--json", "show", "M-0001").data


def test_a_task_is_parked_and_unparked_under_the_new_forms(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Polish", "--verify", OK_CMD)
    assert tp("plan", "park", "T-0001", "--reason", "after launch").code == 0
    assert tp("--json", "show", "T-0001").data["parked"]["reason"] == "after launch"
    assert tp("plan", "unpark", "T-0001").code == 0
    assert "parked" not in tp("--json", "show", "T-0001").data


def test_unlock_and_reconcile_run_under_the_new_forms(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Polish", "--verify", OK_CMD)
    # Outside a registered project unlock refuses; it refuses alike under both names.
    old = tp("--json", "unlock", "T-0001")
    new = tp("--json", "plan", "unlock", "T-0001")
    assert old.out == new.out
    assert old.code == new.code
    assert "tp unlock is now tp plan unlock" in old.err
    assert tp("plan", "reconcile", "--help").code == 0


def test_a_bare_tp_plan_prints_the_group_help(tp: Runner) -> None:
    result = tp("plan")
    assert result.code == 0
    for name in ("focus", "unfocus", "park", "unpark", "reconcile", "unlock"):
        assert name in result.err
