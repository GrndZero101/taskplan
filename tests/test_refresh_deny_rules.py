"""T-0150: the `tp task` forms of the guarded commands are denied, and `--refresh` merges them in.

`refresh_claude` brings the deny rules up to `DENIED` and touches nothing else in the settings
file, so a project refreshed before `tp task` exists already denies `tp task approve`.
"""

import json
from pathlib import Path
from typing import Any

from taskplan.claude_setup import DENIED, ClaudeChoices, refresh_claude
from tests.helpers import Runner

GUARDED = (
    "approve *",
    "reopen *",
    "edit * --allow-path *",
    "add * --allow-path *",
    "unblock * --reset-rounds*",
)
SETTINGS = ".claude/settings.json"
OWN_RULE = "Bash(rm -rf *)"


def _write_settings(root: Path, settings: dict[str, Any]) -> Path:
    path = root / SETTINGS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return path


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _old_settings() -> dict[str, Any]:
    """Return settings an older `tp` wrote, plus the project's own env, rules and hooks."""
    hook = {"type": "command", "command": "tp", "args": ["hook", "session-start"]}
    return {
        "env": {"TP_JSON": "0", "MINE": "1"},
        "permissions": {
            "allow": ["Bash(uv *)"],
            "deny": [OWN_RULE, "Bash(tp approve *)", "Bash(tp reopen *)"],
        },
        "hooks": {"SessionStart": [{"hooks": [hook]}]},
    }


def test_denied_holds_the_old_and_the_task_form_of_each_guarded_command() -> None:
    for guarded in GUARDED:
        assert f"Bash(tp {guarded})" in DENIED
        assert f"Bash(tp task {guarded})" in DENIED


def test_refresh_adds_missing_deny_rules_and_leaves_the_rest(tmp_path: Path) -> None:
    before = _old_settings()
    path = _write_settings(tmp_path, before)
    result = refresh_claude(tmp_path, ClaudeChoices())
    after = _read(path)
    deny = after["permissions"]["deny"]
    assert deny[:3] == before["permissions"]["deny"]
    assert set(deny) == {OWN_RULE, *DENIED}
    assert len(deny) == len(set(deny))
    assert after["env"] == before["env"]
    assert after["permissions"]["allow"] == before["permissions"]["allow"]
    assert after["hooks"] == before["hooks"]
    assert set(after) == set(before)
    assert SETTINGS in result.updated


def test_refresh_adds_only_deny_to_a_file_without_permissions(tmp_path: Path) -> None:
    path = _write_settings(tmp_path, {"env": {"MINE": "1"}})
    refresh_claude(tmp_path, ClaudeChoices())
    assert _read(path) == {"env": {"MINE": "1"}, "permissions": {"deny": list(DENIED)}}


def test_a_second_refresh_changes_nothing(tmp_path: Path) -> None:
    path = _write_settings(tmp_path, _old_settings())
    refresh_claude(tmp_path, ClaudeChoices())
    first = path.read_bytes()
    result = refresh_claude(tmp_path, ClaudeChoices())
    assert path.read_bytes() == first
    assert SETTINGS in result.unchanged
    assert SETTINGS not in result.updated


def test_refresh_leaves_an_up_to_date_file_byte_for_byte(tmp_path: Path) -> None:
    path = tmp_path / SETTINGS
    path.parent.mkdir(parents=True)
    text = '{"permissions": {"deny": ' + json.dumps(list(DENIED)) + "}}"
    path.write_text(text, encoding="utf-8")
    result = refresh_claude(tmp_path, ClaudeChoices())
    assert path.read_text(encoding="utf-8") == text
    assert SETTINGS in result.unchanged


def test_refresh_creates_no_settings_file(tmp_path: Path) -> None:
    result = refresh_claude(tmp_path, ClaudeChoices())
    assert not (tmp_path / SETTINGS).exists()
    assert SETTINGS not in result.changed()


def test_refresh_merges_into_the_chosen_settings_file(tmp_path: Path) -> None:
    local = ".claude/settings.local.json"
    path = tmp_path / local
    path.parent.mkdir(parents=True)
    path.write_text("{}\n", encoding="utf-8")
    result = refresh_claude(tmp_path, ClaudeChoices(settings_file=local))
    assert _read(path)["permissions"]["deny"] == list(DENIED)
    assert local in result.updated
    assert not (tmp_path / SETTINGS).exists()


def test_init_refresh_brings_back_the_task_forms(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    path = tmp_path / SETTINGS
    settings = _read(path)
    settings["permissions"]["deny"] = [rule for rule in DENIED if "tp task " not in rule]
    _write_settings(tmp_path, settings)
    tp("init", "--claude", "--refresh")
    assert set(_read(path)["permissions"]["deny"]) == set(DENIED)
