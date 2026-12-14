"""The shipped skill's core stays small, and its index and its reference files agree."""

import re

from taskplan.skill_tree import SKILL_ENTRY, shipped_skill

CORE_LIMIT = 6000
REFERENCE = re.compile(r"reference/[a-z0-9_-]+\.md")


def _core() -> str:
    return shipped_skill()[SKILL_ENTRY]


def _named_in_core() -> set[str]:
    return set(REFERENCE.findall(_core()))


def _shipped_references() -> set[str]:
    return {name for name in shipped_skill() if name.startswith("reference/")}


def test_the_core_is_at_most_six_thousand_characters() -> None:
    assert len(_core()) <= CORE_LIMIT


def test_every_reference_the_core_names_is_shipped() -> None:
    named = _named_in_core()
    assert named, "the core names no reference"
    assert named <= _shipped_references()


def test_every_shipped_reference_is_named_in_the_core() -> None:
    assert _shipped_references() <= _named_in_core()


def test_the_core_teaches_the_one_call_loop() -> None:
    core = _core()
    assert core.startswith("---\nname: taskplan\ndescription: ")
    for step in (
        "tp task next --start --brief",
        "tp task verify ID",
        "tp task done ID --fold-plan",
    ):
        assert step in core, step
    assert "tp task done ID --commit-head --commit-plan" in core, "the fallback for a pushed commit"


def test_the_core_holds_the_exit_codes_and_the_rules_never_to_break() -> None:
    core = _core()
    for heading in ("## The loop", "## Never", "## JSON contract", "## Block or retry?"):
        assert heading in core, heading
    for code in ("E_VERIFY_FAILED", "E_UNRECONCILED", "E_STORE_FEATURE"):
        assert code in core, code
    for rule in ("`--force`", "`.plan/config.toml`", "`.plan/*.jsonl`", "`tp question ask ID"):
        assert rule in core, rule
