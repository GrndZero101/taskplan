"""T-0155: the shipped skill walks an agent through moving a project to the new command names."""

from taskplan.skill_tree import SKILL_ENTRY, shipped_skill
from tests.helpers import Runner

MIGRATING = "reference/migrating.md"


def _guide() -> str:
    return shipped_skill()[MIGRATING]


def test_the_guide_ships_with_the_skill_and_the_core_names_it() -> None:
    skill = shipped_skill()
    assert MIGRATING in skill
    assert MIGRATING in skill[SKILL_ENTRY]


def test_the_guide_gives_the_steps_in_order() -> None:
    guide = _guide()
    steps = (
        "tp init --claude --refresh",
        "tp store old-names",
        "tp task edit T-0001 --verify",
        "No old command names in this project's files.",
        "git commit",
    )
    places = [guide.index(step) for step in steps]
    assert places == sorted(places), steps


def test_the_guide_covers_the_loop_script_refresh_never_touches() -> None:
    guide = _guide()
    assert "scripts/tp-loop.sh" in guide
    assert "edit freely" in guide
    assert "delete" in guide


def test_the_guide_names_only_commands_that_exist(tp: Runner) -> None:
    for argv in (
        ["init", "--help"],
        ["store", "old-names", "--help"],
        ["task", "edit", "--help"],
    ):
        assert tp(*argv).code == 0, argv
    help_text = tp("init", "--help").out
    assert "--refresh" in help_text
    assert "--verify" in tp("task", "edit", "--help").out


def test_the_guide_keeps_the_rules_never_to_break() -> None:
    guide = _guide()
    assert "## Never" in guide
    assert "`.plan/*.jsonl`" in guide
    assert "deny rule" in guide
