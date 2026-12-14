"""`tp init --claude` writing to the files a project names, for one whose CLAUDE.md and
settings.json belong to a template, and which has its own Stop hook."""

import json
import tomllib
from pathlib import Path

import pytest

from taskplan.claude_setup import BEGIN_MARKER, DENIED, END_MARKER, FILE_HEADING
from taskplan.skill_scope import PROJECT_SKILL_DIR
from taskplan.skill_tree import shipped_skill
from tests.helpers import Runner

TEMPLATE_CLAUDE_MD = "# Template rules\n\nOwned by the template.\n"
TEMPLATE_SETTINGS = (
    '{\n  "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "gate"}]}]}\n}\n'
)
RULES = ".claude/rules/taskplan.md"
LOCAL = ".claude/settings.local.json"
CHOSEN = (
    "--instructions-file",
    RULES,
    "--settings-file",
    LOCAL,
    "--no-stop-hook",
    "--no-loop-script",
)


def _template_repo(root: Path) -> None:
    """Write the template-owned CLAUDE.md and settings.json."""
    (root / "CLAUDE.md").write_text(TEMPLATE_CLAUDE_MD, encoding="utf-8")
    (root / ".claude").mkdir()
    (root / ".claude" / "settings.json").write_text(TEMPLATE_SETTINGS, encoding="utf-8")


def _read(root: Path, name: str) -> str:
    return (root / name).read_text(encoding="utf-8")


def _snapshot(root: Path) -> dict[str, str]:
    """Return the text of every integration file that exists."""
    names = ["CLAUDE.md", ".claude/settings.json", RULES, LOCAL]
    names.append(".claude/skills/taskplan/SKILL.md")
    return {name: _read(root, name) for name in names if (root / name).exists()}


def test_init_writes_only_the_named_files(tp: Runner, tmp_path: Path) -> None:
    _template_repo(tmp_path)
    result = tp("--json", "init", "--claude", *CHOSEN)
    assert result.code == 0
    skill_files = [f"{PROJECT_SKILL_DIR}/{name}" for name in shipped_skill()]
    assert result.data["claude"]["created"] == [RULES, *skill_files, LOCAL]
    assert _read(tmp_path, "CLAUDE.md") == TEMPLATE_CLAUDE_MD
    assert _read(tmp_path, ".claude/settings.json") == TEMPLATE_SETTINGS
    assert not (tmp_path / "scripts").exists()
    rules = _read(tmp_path, RULES)
    assert rules.startswith(f"{FILE_HEADING}\n\n{BEGIN_MARKER}")
    assert rules.rstrip().endswith(END_MARKER)
    local = json.loads(_read(tmp_path, LOCAL))
    session_start = {"type": "command", "command": "tp", "args": ["hook", "session-start"]}
    assert local["hooks"] == {"SessionStart": [{"hooks": [session_start]}]}
    assert local["permissions"]["deny"] == list(DENIED)
    assert local["permissions"]["allow"] == ["Bash(tp *)"]
    config = tomllib.loads(_read(tmp_path, ".plan/config.toml"))
    assert config["claude_instructions_file"] == RULES
    assert config["claude_settings_file"] == LOCAL
    assert config["claude_stop_hook"] is False
    assert config["claude_loop_script"] is False


def test_saved_choices_are_used_again(tp: Runner, tmp_path: Path) -> None:
    _template_repo(tmp_path)
    tp("init", "--claude", *CHOSEN)
    before = _snapshot(tmp_path)
    again = tp("--json", "init", "--claude").data
    assert again["claude"]["created"] == again["claude"]["updated"] == []
    assert again["updated"] == []
    assert _snapshot(tmp_path) == before


def test_refresh_touches_only_the_rules_block_and_the_skill(tp: Runner, tmp_path: Path) -> None:
    _template_repo(tmp_path)
    tp("init", "--claude", *CHOSEN)
    stale_block = f"{BEGIN_MARKER}\nold snippet\n{END_MARKER}\n"
    (tmp_path / RULES).write_text(stale_block, encoding="utf-8")
    skill = tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md"
    skill.write_text("an older skill\n", encoding="utf-8")
    assert "--refresh" in tp("hook", "session-start").out
    before = _snapshot(tmp_path)
    result = tp("--json", "init", "--claude", "--refresh")
    assert result.data["claude"]["updated"] == [RULES, ".claude/skills/taskplan/SKILL.md"]
    after = _snapshot(tmp_path)
    changed = sorted(name for name in after if after[name] != before[name])
    assert changed == [RULES, ".claude/skills/taskplan/SKILL.md"]
    assert "old snippet" not in after[RULES]
    assert "--refresh" not in tp("hook", "session-start").out


@pytest.mark.parametrize("flag", ["--refresh", "--force"])
def test_replacing_the_skill_removes_what_tp_does_not_ship_and_nothing_else(
    tp: Runner, tmp_path: Path, flag: str
) -> None:
    tp("init", "--claude", *CHOSEN)
    skill_dir = tmp_path / ".claude" / "skills" / "taskplan"
    # Not under reference/, which the shipped tree fills, so pruning its emptied directory shows.
    stray = skill_dir / "old" / "dropped.md"
    stray.parent.mkdir()
    stray.write_text("no longer shipped\n", encoding="utf-8")
    neighbour = tmp_path / ".claude" / "skills" / "mine" / "SKILL.md"
    neighbour.parent.mkdir()
    neighbour.write_text("my own skill\n", encoding="utf-8")
    assert "--refresh" in tp("hook", "session-start").out
    before = _snapshot(tmp_path)
    result = tp("--json", "init", "--claude", flag)
    assert result.data["claude"]["removed"] == [".claude/skills/taskplan/old/dropped.md"]
    assert not stray.parent.exists()
    assert (skill_dir / "SKILL.md").is_file()
    assert neighbour.read_text(encoding="utf-8") == "my own skill\n"
    assert _snapshot(tmp_path) == before
    assert "--refresh" not in tp("hook", "session-start").out


def test_a_stale_block_in_claude_md_is_reported(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    claude_md = tmp_path / "CLAUDE.md"
    claude_md.write_text(f"{BEGIN_MARKER}\nold snippet\n{END_MARKER}\n", encoding="utf-8")
    assert "--refresh" in tp("hook", "session-start").out


def test_choosing_the_defaults_saves_nothing(tp: Runner, tmp_path: Path) -> None:
    tp("init")
    config_before = _read(tmp_path, ".plan/config.toml")
    result = tp(
        "--json", "init", "--claude", "--stop-hook", "--settings-file", ".claude/settings.json"
    )
    assert result.code == 0
    assert result.data["updated"] == []
    assert _read(tmp_path, ".plan/config.toml") == config_before


def test_switching_a_choice_back_removes_it(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude", "--no-loop-script")
    assert "claude_loop_script" in _read(tmp_path, ".plan/config.toml")
    result = tp("--json", "init", "--claude", "--loop-script")
    assert result.data["updated"] == [".plan/config.toml"]
    assert "claude_loop_script" not in _read(tmp_path, ".plan/config.toml")
    assert (tmp_path / "scripts" / "tp-loop.sh").is_file()


def test_integration_flags_need_claude(tp: Runner, tmp_path: Path) -> None:
    result = tp("--json", "init", "--no-stop-hook")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert not (tmp_path / ".plan").exists()


def test_a_file_outside_the_repository_is_refused(tp: Runner, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    result = tp("--json", "--root", str(repo), "init", "--claude", "--settings-file", "../x.json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert not (tmp_path / "x.json").exists()
