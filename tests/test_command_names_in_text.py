"""tp's own text names every moved command by its grouped form, never its old top-level name.

The moved names come from the alias registrations (`aliases.moves`), so a command that moves later
is caught without editing this test. Two places keep old names on purpose: `aliases.py`, which
describes them, and the deny rules (`Bash(tp ...)`), which stay while the aliases live.
"""

import re
from pathlib import Path

import pytest
import typer.main

import taskplan
from taskplan.aliases import Move, moves
from taskplan.cli import app
from taskplan.old_names import old_name_pattern

PACKAGE = Path(taskplan.__file__).parent
TEXT_SUFFIXES = frozenset({".py", ".md", ".txt", ".sh", ".tcss"})
KEEPS_OLD_NAMES = frozenset({PACKAGE / "aliases.py"})
DENY_RULE = "Bash(tp"


def _moves() -> list[Move]:
    """Return every alias beside its grouped form."""
    return moves(typer.main.get_group(app))


def _text_files() -> list[Path]:
    """Return every text file tp ships, the assets included, but those that keep old names."""
    found = [path for path in sorted(PACKAGE.rglob("*")) if path.suffix in TEXT_SUFFIXES]
    return [path for path in found if path not in KEEPS_OLD_NAMES]


def _hits(path: Path, pattern: re.Pattern[str]) -> list[str]:
    """Return `path:line: text` for each line of `path` that names an old command."""
    hits: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        if DENY_RULE in line or not pattern.search(line):
            continue
        hits.append(f"{path.relative_to(PACKAGE)}:{number}: {line.strip()}")
    return hits


def test_the_moved_names_come_from_the_aliases() -> None:
    found = {move.old: move.new for move in _moves()}
    assert found["next"] == "task next"
    assert found["questions"] == "question list"
    assert found["export"] == "store export"


def test_the_scan_covers_the_assets() -> None:
    scanned = {path.relative_to(PACKAGE).as_posix() for path in _text_files()}
    assert "assets/claude-snippet.txt" in scanned
    assert "assets/tp-loop.sh" in scanned
    assert "assets/skill/SKILL.md" in scanned


@pytest.mark.parametrize("line", ["run `tp next --start`", "tp --no-json done T-1", "tp questions"])
def test_the_pattern_finds_an_old_name(line: str) -> None:
    assert old_name_pattern(_moves()).search(line)


@pytest.mark.parametrize(
    "line", ["tp task next", "tp store check", "tp doc list", "tp projects check"]
)
def test_the_pattern_passes_a_grouped_form(line: str) -> None:
    assert old_name_pattern(_moves()).search(line) is None


def test_no_text_names_a_moved_command_by_its_old_name() -> None:
    pattern = old_name_pattern(_moves())
    hits: list[str] = []
    for path in _text_files():
        hits.extend(_hits(path, pattern))
    assert not hits, "name the grouped form instead:\n" + "\n".join(hits)
