"""`tp store old-names` lists the old command names left in a project's files; the brief counts them."""

from pathlib import Path

import typer.main

from taskplan.aliases import Move, moves
from taskplan.claude_setup import BEGIN_MARKER, END_MARKER
from taskplan.cli import app
from taskplan.old_names import OldName, find_old_names
from tests.helpers import Runner

CLAUDE_MD = f"""# Project

Run `tp next --start --brief` to begin.

{BEGIN_MARKER}
tp's block: `tp done ID` is rewritten by --refresh, so it is not reported.
{END_MARKER}

Then `tp --no-json verify ID`, and `tp task done ID`.
"""
SETTINGS = """{
  "permissions": {"deny": ["Bash(tp approve *)"]},
  "note": "tp questions"
}
"""


def _moves() -> list[Move]:
    """Return every alias beside its grouped form, as tp registers them."""
    return moves(typer.main.get_group(app))


def _write(root: Path, name: str, text: str) -> None:
    """Write `text` to `root/name`, making its directories."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _project(root: Path) -> None:
    """Write a project whose files name old commands in every place the scan reads or skips."""
    _write(root, "CLAUDE.md", CLAUDE_MD)
    _write(root, "AGENTS.md", "Agents: tp show T-1\n")
    _write(root, ".claude/settings.json", SETTINGS)
    _write(root, ".claude/commands/loop.md", "Loop: tp block ID --reason x\n")
    _write(root, ".claude/skills/taskplan/SKILL.md", "tp next, written by tp itself\n")
    _write(root, ".claude/worktrees/x/CLAUDE.md", "tp next, a copy of the repo\n")
    _write(root, "scripts/loop.sh", '#!/bin/sh\ntp trailer "$1"\n')
    _write(root, "docs/notes.md", "tp next, outside the scanned places\n")
    (root / "scripts" / "blob.bin").write_bytes(b"\xff\xfe tp next")


def test_finds_old_names_outside_tps_block_and_deny_rules(tmp_path: Path) -> None:
    _project(tmp_path)
    hits = find_old_names(tmp_path, [], _moves())
    assert hits == [
        OldName("CLAUDE.md", 3, "tp next", "tp task next"),
        OldName("CLAUDE.md", 9, "tp verify", "tp task verify"),
        OldName("AGENTS.md", 1, "tp show", "tp task show"),
        OldName(".claude/commands/loop.md", 1, "tp block", "tp task block"),
        OldName(".claude/settings.json", 3, "tp questions", "tp question list"),
        OldName("scripts/loop.sh", 2, "tp trailer", "tp task trailer"),
    ]


def test_finds_old_names_in_stored_verify_commands(tp: Runner, store_root: Path) -> None:
    tp("add", "Check the plan", "--verify", "tp check && tp store check")
    store_tasks = tp("--json", "task", "list").data
    task_id = store_tasks[0]["id"]
    hits = tp("--json", "store", "old-names").data
    assert hits == [
        {"path": f"{task_id} verify", "line": 1, "old": "tp check", "new": "tp store check"}
    ]
    assert store_root.is_dir()


def test_the_map_comes_from_the_moves_it_is_given(tmp_path: Path) -> None:
    _write(tmp_path, "CLAUDE.md", "tp next and tp show\n")
    hits = find_old_names(tmp_path, [], [Move("next", "loop next")])
    assert hits == [OldName("CLAUDE.md", 1, "tp next", "tp loop next")]


def test_the_command_prints_one_line_per_hit(tp: Runner, store_root: Path) -> None:
    _project(store_root)
    result = tp("--no-json", "store", "old-names")
    assert result.code == 0
    lines = result.out.splitlines()
    assert lines[0] == "CLAUDE.md:3: tp next -> tp task next"
    assert len(lines) == 6


def test_the_command_says_when_there_are_none(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--no-json", "store", "old-names")
    assert result.code == 0
    assert result.out == "No old command names in this project's files.\n"
    assert tp("--json", "store", "old-names").data == []


def test_the_session_brief_counts_the_hits(tp: Runner, store_root: Path) -> None:
    assert "tp store old-names" not in tp("hook", "session-start").out
    _project(store_root)
    brief = tp("hook", "session-start").out
    assert "6 old tp command names left in this project's files" in brief
    assert "`tp store old-names`" in brief
