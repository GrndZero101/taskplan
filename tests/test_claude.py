"""M7: `tp init --claude` merge logic, `tp hook session-start`, and the `tp hook stop` matrix.

The Stop hook reads its JSON from stdin, so those tests go through typer's `CliRunner`, which
can feed stdin; everything else runs through `main` like the other CLI tests.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from taskplan.claude_setup import (
    BEGIN_MARKER,
    DENIED,
    END_MARKER,
    ClaudeChoices,
    asset_text,
    install_claude,
    integration_is_stale,
    merge_claude_md,
    merge_settings,
    refresh_claude,
)
from taskplan.cli import app
from taskplan.errors import TpError
from taskplan.hooks import BRIEF_LIMIT, HookState, read_hook_state, session_brief, stop_decision
from taskplan.models import Note, Status, Task
from taskplan.skill_scope import PROJECT_SKILL_DIR, skill_text
from taskplan.skill_tree import shipped_skill
from tests.helpers import Runner

STAMP = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
SESSION_START = {"type": "command", "command": "tp", "args": ["hook", "session-start"]}


def make(task_id: str, **fields: object) -> Task:
    data: dict[str, object] = {
        "id": task_id,
        "title": f"Task {task_id}",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    data.update(fields)
    return Task.model_validate(data)


# --- init --claude ------------------------------------------------------------------------------


def _project_skill_files() -> list[str]:
    """Return every shipped skill file as `tp init --claude` names it in the project."""
    return [f"{PROJECT_SKILL_DIR}/{name}" for name in shipped_skill()]


def _reference(root: Path, name: str) -> str:
    """Return the text of the installed project skill's `reference/<name>`."""
    path = root / PROJECT_SKILL_DIR / "reference" / name
    return path.read_text(encoding="utf-8")


def test_init_claude_creates_every_piece(tp: Runner, tmp_path: Path) -> None:
    result = tp("--json", "init", "--claude")
    assert result.code == 0
    created = result.data["claude"]["created"]
    assert created == [
        "CLAUDE.md",
        *_project_skill_files(),
        ".claude/settings.json",
        "scripts/tp-loop.sh",
    ]
    assert ".claude/skills/taskplan/reference/reconcile.md" in created
    claude_md = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude_md.startswith(f"# Project instructions\n\n{BEGIN_MARKER}\n")
    assert "## Task tracking" in claude_md
    assert "tp task next --start --brief" in claude_md
    assert "tp task done ID --fold-plan" in claude_md
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["env"] == {"TP_JSON": "1", "TP_ACTOR": "claude"}
    assert settings["permissions"]["allow"] == ["Bash(tp *)"]
    assert settings["hooks"]["SessionStart"] == [{"hooks": [SESSION_START]}]
    assert settings["hooks"]["Stop"][0]["hooks"][0]["args"] == ["hook", "stop"]
    skill = (tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: taskplan\n")
    loop = (tmp_path / "scripts" / "tp-loop.sh").read_text(encoding="utf-8")
    assert loop.startswith("#!/usr/bin/env bash")
    assert "tp store export plan -o PLAN.md" in loop


def test_the_skill_teaches_reconciling(tp: Runner, tmp_path: Path) -> None:
    tp("--json", "init", "--claude")
    skill = _reference(tmp_path, "reconcile.md")
    assert "## Reconciling the plan" in skill
    assert "tp plan reconcile --apply" in skill
    assert "E_UNRECONCILED" in skill


def test_the_skill_teaches_decisions(tp: Runner, tmp_path: Path) -> None:
    tp("--json", "init", "--claude")
    skill = _reference(tmp_path, "owner.md")
    assert "## Decisions" in skill
    for command in (
        "tp question decisions --json",
        "tp question decide ID N KEY",
        "tp question decide ID N --agent",
    ):
        assert command in skill, command
    assert "(Recommended)" in skill
    assert "Let the agent decide" in skill
    assert "--blocking" in skill
    assert "E_OPEN_DECISION" in skill


def test_the_skill_teaches_parking(tp: Runner, tmp_path: Path) -> None:
    tp("--json", "init", "--claude")
    skill = _reference(tmp_path, "reconcile.md")
    assert "## Parked work" in skill
    assert "tp plan unpark ID" in skill
    assert "--with-dependents" in skill


def test_init_claude_twice_changes_nothing(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    before = (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
    second = tp("--json", "init", "--claude").data["claude"]
    assert second["created"] == second["updated"] == []
    assert (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8") == before
    assert (tmp_path / "CLAUDE.md").read_text(encoding="utf-8").count(BEGIN_MARKER) == 1


def test_init_claude_merges_existing_files(tp: Runner, tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("# House rules\n\nBe kind.\n", encoding="utf-8")
    existing = {
        "env": {"TP_ACTOR": "robot", "OTHER": "1"},
        "permissions": {"allow": ["Bash(git:*)"]},
        "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "uv", "args": ["run", "gate"]}]}]
        },
        "model": "keep-me",
    }
    settings_path = tmp_path / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.write_text(json.dumps(existing), encoding="utf-8")
    result = tp("--json", "init", "--claude").data["claude"]
    assert "CLAUDE.md" in result["updated"]
    claude_md = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude_md.startswith("# House rules\n\nBe kind.\n\n" + BEGIN_MARKER)
    merged = json.loads(settings_path.read_text(encoding="utf-8"))
    assert merged["model"] == "keep-me"
    assert merged["env"] == {"TP_ACTOR": "robot", "OTHER": "1", "TP_JSON": "1"}
    assert merged["permissions"]["allow"] == ["Bash(git:*)", "Bash(tp *)"]
    assert len(merged["hooks"]["Stop"]) == 2
    assert merged["hooks"]["Stop"][0]["hooks"][0]["command"] == "uv"


def test_init_claude_force_refreshes_tp_owned_content(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    skill = tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md"
    skill.write_text("edited\n", encoding="utf-8")
    claude_md = tmp_path / "CLAUDE.md"
    claude_md.write_text(
        claude_md.read_text(encoding="utf-8").replace("Never edit", "Please never edit"),
        encoding="utf-8",
    )
    kept = tp("--json", "init", "--claude").data["claude"]
    assert skill.read_text(encoding="utf-8") == "edited\n"
    assert ".claude/skills/taskplan/SKILL.md" in kept["unchanged"]
    forced = tp("--json", "init", "--claude", "--force").data["claude"]
    assert set(forced["updated"]) == {"CLAUDE.md", ".claude/skills/taskplan/SKILL.md"}
    assert skill.read_text(encoding="utf-8").startswith("---\nname: taskplan")
    assert "Please never edit" not in claude_md.read_text(encoding="utf-8")


def test_refresh_updates_the_skill_the_block_and_only_the_deny_rules(
    tp: Runner, tmp_path: Path
) -> None:
    tp("init", "--claude")
    skill = tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md"
    claude_md = tmp_path / "CLAUDE.md"
    settings = tmp_path / ".claude" / "settings.json"
    loop = tmp_path / "scripts" / "tp-loop.sh"
    skill.write_text("an older skill\n", encoding="utf-8")
    block = claude_md.read_text(encoding="utf-8")
    claude_md.write_text(
        "# Repo rules\n\n" + block.replace("Never edit", "Old wording") + "\nKeep me.\n",
        encoding="utf-8",
    )
    settings.write_text(json.dumps({"hooks": {}, "env": {"MINE": "1"}}), encoding="utf-8")
    loop.write_text("#!/usr/bin/env bash\n# customised\n", encoding="utf-8")
    refreshed = tp("--json", "init", "--refresh").data["claude"]
    assert set(refreshed["updated"]) == {
        "CLAUDE.md",
        ".claude/skills/taskplan/SKILL.md",
        ".claude/settings.json",
    }
    assert skill.read_text(encoding="utf-8").startswith("---\nname: taskplan\n")
    text = claude_md.read_text(encoding="utf-8")
    assert text.startswith("# Repo rules\n\n")
    assert text.endswith("\nKeep me.\n")
    assert "Old wording" not in text
    assert json.loads(settings.read_text(encoding="utf-8")) == {
        "hooks": {},
        "env": {"MINE": "1"},
        "permissions": {"deny": list(DENIED)},
    }
    assert loop.read_text(encoding="utf-8") == "#!/usr/bin/env bash\n# customised\n"
    again = tp("--json", "init", "--claude", "--refresh").data["claude"]
    assert again["updated"] == []


def test_refresh_and_force_are_exclusive(tp: Runner) -> None:
    assert tp("--json", "init", "--refresh", "--force").error["code"] == "E_USAGE"


def test_a_removed_stop_hook_stays_removed(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    settings_path = tmp_path / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    del settings["hooks"]["Stop"]
    settings_path.write_text(json.dumps(settings), encoding="utf-8")
    tp("init", "--claude")
    assert "Stop" not in json.loads(settings_path.read_text(encoding="utf-8"))["hooks"]
    tp("init", "--claude", "--force")
    restored = json.loads(settings_path.read_text(encoding="utf-8"))["hooks"]
    assert restored["Stop"][0]["hooks"][0]["args"] == ["hook", "stop"]
    assert len(restored["SessionStart"]) == 1


def test_session_start_says_when_the_skill_is_stale(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    assert "--refresh" not in tp("hook", "session-start").out
    skill = tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md"
    skill.write_text("an older skill\n", encoding="utf-8")
    assert "`tp init --claude --refresh`" in tp("hook", "session-start").out
    tp("init", "--refresh")
    assert "--refresh" not in tp("hook", "session-start").out


def _user_skill(tmp_path: Path) -> Path:
    return tmp_path / "claude-home" / "skills" / "taskplan" / "SKILL.md"


def test_init_scope_user_writes_the_user_copy_and_removes_the_project_one(
    tp: Runner, tmp_path: Path
) -> None:
    tp("init", "--claude")
    project_skill = tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md"
    assert project_skill.exists()
    result = tp("--json", "init", "--claude", "--scope", "user")
    assert result.code == 0
    assert str(_user_skill(tmp_path)) in result.data["claude"]["created"]
    assert result.data["claude"]["removed"] == _project_skill_files()
    assert _user_skill(tmp_path).read_text(encoding="utf-8") == skill_text()
    assert not project_skill.exists()
    config = (tmp_path / ".plan" / "config.toml").read_text(encoding="utf-8")
    assert 'claude_skill_scope = "user"' in config


def test_scope_user_replaces_a_stale_user_copy(tp: Runner, tmp_path: Path) -> None:
    _user_skill(tmp_path).parent.mkdir(parents=True)
    _user_skill(tmp_path).write_text("an older skill\n", encoding="utf-8")
    tp("init", "--claude")
    result = tp("--json", "init", "--claude", "--scope", "user")
    assert _user_skill(tmp_path).read_text(encoding="utf-8") == skill_text()
    assert result.data["claude"]["removed"] == _project_skill_files()


def test_scope_user_on_a_fresh_repo_removes_nothing(tp: Runner, tmp_path: Path) -> None:
    result = tp("--json", "init", "--claude", "--scope", "user")
    assert result.data["claude"]["removed"] == []
    assert _user_skill(tmp_path).exists()


def test_scope_user_says_what_it_removed(tp: Runner) -> None:
    tp("init", "--claude")
    result = tp("init", "--claude", "--scope", "user")
    assert "removed: .claude/skills/taskplan/SKILL.md" in result.out


def test_refresh_in_a_user_scope_repo_rewrites_the_user_copy(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude", "--scope", "user")
    _user_skill(tmp_path).write_text("an older skill\n", encoding="utf-8")
    result = tp("--json", "init", "--refresh")
    assert str(_user_skill(tmp_path)) in result.data["claude"]["updated"]
    assert _user_skill(tmp_path).read_text(encoding="utf-8") == skill_text()
    assert not (tmp_path / ".claude" / "skills").exists()


def test_session_start_says_when_the_user_skill_is_stale(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude", "--scope", "user")
    assert "--refresh" not in tp("hook", "session-start").out
    _user_skill(tmp_path).unlink()
    assert "`tp init --claude --refresh`" in tp("hook", "session-start").out


def _tree(directory: Path) -> dict[str, str]:
    """Return the text of every file under `directory`, by POSIX path relative to it."""
    files: dict[str, str] = {}
    for path in directory.rglob("*"):
        if path.is_file():
            files[path.relative_to(directory).as_posix()] = path.read_text(encoding="utf-8")
    return files


@pytest.mark.parametrize("scope", ["project", "user"])
def test_init_claude_writes_every_shipped_file(tp: Runner, tmp_path: Path, scope: str) -> None:
    result = tp("--json", "init", "--claude", "--scope", scope)
    assert result.code == 0
    home = tmp_path if scope == "project" else tmp_path / "claude-home"
    prefix = ".claude/skills/taskplan" if scope == "project" else "skills/taskplan"
    assert _tree(home / prefix) == shipped_skill()


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a skill tree of two files, the second in a subdirectory, standing in for the wheel's."""
    top = tmp_path / "source"
    (top / "reference").mkdir(parents=True)
    (top / "SKILL.md").write_text("---\nname: taskplan\n---\n", encoding="utf-8")
    (top / "reference" / "extra.md").write_text("# Extra\n", encoding="utf-8")
    return top


def test_install_writes_the_whole_tree_in_the_project(tmp_path: Path, source: Path) -> None:
    result = install_claude(tmp_path, ClaudeChoices(), source=source)
    names = [f"{PROJECT_SKILL_DIR}/SKILL.md", f"{PROJECT_SKILL_DIR}/reference/extra.md"]
    assert result.created[1:3] == names
    assert _tree(tmp_path / PROJECT_SKILL_DIR) == shipped_skill(source)
    assert not integration_is_stale(tmp_path, "CLAUDE.md", source=source)
    again = install_claude(tmp_path, ClaudeChoices(), source=source)
    assert again.created == again.updated == again.removed == []


def test_install_writes_the_whole_tree_for_the_user(tmp_path: Path, source: Path) -> None:
    install_claude(tmp_path, ClaudeChoices(), source=source)
    (tmp_path / PROJECT_SKILL_DIR / "notes.md").write_text("mine\n", encoding="utf-8")
    config = tmp_path / "cfg"
    user = ClaudeChoices(skill_scope="user")
    result = install_claude(tmp_path, user, config_dir=config, source=source)
    directory = config / "skills" / "taskplan"
    assert _tree(directory) == shipped_skill(source)
    assert str(directory / "reference" / "extra.md") in result.created
    assert result.removed == [
        f"{PROJECT_SKILL_DIR}/SKILL.md",
        f"{PROJECT_SKILL_DIR}/notes.md",
        f"{PROJECT_SKILL_DIR}/reference/extra.md",
    ]
    assert not (tmp_path / PROJECT_SKILL_DIR).exists()
    assert not integration_is_stale(tmp_path, "CLAUDE.md", "user", config, source)
    (directory / "reference" / "extra.md").unlink()
    assert integration_is_stale(tmp_path, "CLAUDE.md", "user", config, source)


def _litter(root: Path) -> tuple[Path, Path, Path]:
    """Put a stray file in tp's skill directory, and two files beside it that are not tp's."""
    stray = root / PROJECT_SKILL_DIR / "reference" / "dropped.md"
    stray.write_text("no longer shipped\n", encoding="utf-8")
    neighbour = root / ".claude" / "skills" / "mine" / "SKILL.md"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_text("my own skill\n", encoding="utf-8")
    beside = root / ".claude" / "skills" / "notes.md"
    beside.write_text("mine\n", encoding="utf-8")
    return stray, neighbour, beside


def test_plain_init_leaves_a_stray_skill_file(tmp_path: Path, source: Path) -> None:
    install_claude(tmp_path, ClaudeChoices(), source=source)
    stray, _, _ = _litter(tmp_path)
    assert integration_is_stale(tmp_path, "CLAUDE.md", source=source)
    result = install_claude(tmp_path, ClaudeChoices(), source=source)
    assert result.removed == []
    assert stray.exists()


def test_force_removes_what_tp_no_longer_ships_and_nothing_else(
    tmp_path: Path, source: Path
) -> None:
    install_claude(tmp_path, ClaudeChoices(), source=source)
    stray, neighbour, beside = _litter(tmp_path)
    result = install_claude(tmp_path, ClaudeChoices(), force=True, source=source)
    assert result.removed == [f"{PROJECT_SKILL_DIR}/reference/dropped.md"]
    assert not stray.exists()
    assert neighbour.read_text(encoding="utf-8") == "my own skill\n"
    assert beside.read_text(encoding="utf-8") == "mine\n"
    assert _tree(tmp_path / PROJECT_SKILL_DIR) == shipped_skill(source)


def test_refresh_removes_what_tp_no_longer_ships_and_prunes_emptied_dirs(
    tmp_path: Path, source: Path
) -> None:
    install_claude(tmp_path, ClaudeChoices(), source=source)
    stray, neighbour, beside = _litter(tmp_path)
    old = tmp_path / PROJECT_SKILL_DIR / "old" / "gone.md"
    old.parent.mkdir()
    old.write_text("old\n", encoding="utf-8")
    (tmp_path / PROJECT_SKILL_DIR / "reference" / "extra.md").write_text("x\n", encoding="utf-8")
    result = refresh_claude(tmp_path, source=source)
    assert f"{PROJECT_SKILL_DIR}/reference/extra.md" in result.updated
    assert set(result.removed) == {
        f"{PROJECT_SKILL_DIR}/old/gone.md",
        f"{PROJECT_SKILL_DIR}/reference/dropped.md",
    }
    assert not stray.exists()
    assert not old.parent.exists()
    assert neighbour.exists()
    assert beside.exists()
    assert _tree(tmp_path / PROJECT_SKILL_DIR) == shipped_skill(source)
    assert not integration_is_stale(tmp_path, "CLAUDE.md", source=source)


def test_refresh_removes_a_stray_file_from_the_user_copy(tmp_path: Path, source: Path) -> None:
    config = tmp_path / "cfg"
    user = ClaudeChoices(skill_scope="user")
    install_claude(tmp_path, user, config_dir=config, source=source)
    stray = config / "skills" / "taskplan" / "reference" / "dropped.md"
    stray.write_text("no longer shipped\n", encoding="utf-8")
    beside = config / "skills" / "mine.md"
    beside.write_text("mine\n", encoding="utf-8")
    result = refresh_claude(tmp_path, user, config_dir=config, source=source)
    assert result.removed == [str(stray)]
    assert not stray.exists()
    assert beside.exists()


def test_scope_project_is_not_saved(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude", "--scope", "user")
    tp("init", "--claude", "--scope", "project")
    config = (tmp_path / ".plan" / "config.toml").read_text(encoding="utf-8")
    assert "claude_skill_scope" not in config
    assert (tmp_path / ".claude" / "skills" / "taskplan" / "SKILL.md").exists()
    assert _user_skill(tmp_path).exists()


def test_scope_needs_claude_or_refresh(tp: Runner) -> None:
    result = tp("--json", "init", "--scope", "user")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_init_claude_refuses_invalid_settings(tp: Runner, tmp_path: Path) -> None:
    settings_path = tmp_path / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.write_text("{not json", encoding="utf-8")
    result = tp("--json", "init", "--claude")
    assert result.code == 1
    assert settings_path.read_text(encoding="utf-8") == "{not json"


def test_merge_claude_md_keeps_text_after_the_block() -> None:
    old = f"intro\n\n{BEGIN_MARKER}\nold\n{END_MARKER}\n\noutro\n"
    merged = merge_claude_md(old, force=True)
    assert merged is not None
    assert merged.startswith("intro\n\n" + BEGIN_MARKER)
    assert merged.endswith(f"{END_MARKER}\n\noutro\n")
    assert merge_claude_md(old, force=False) is None


def test_merge_claude_md_heads_only_a_new_or_empty_file() -> None:
    for existing in (None, "", "\n"):
        merged = merge_claude_md(existing, force=False)
        assert merged is not None
        assert merged.startswith(f"# Project instructions\n\n{BEGIN_MARKER}\n")
    appended = merge_claude_md("# Mine\n", force=False)
    assert appended is not None
    assert appended.startswith(f"# Mine\n\n{BEGIN_MARKER}\n")


def test_merge_settings_recognises_the_shell_form_hook() -> None:
    settings = {
        "hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": "tp hook session-start"}]}]
        }
    }
    assert len(merge_settings(settings, force=False)["hooks"]["SessionStart"]) == 1


def test_merge_settings_rejects_a_wrong_shape() -> None:
    with pytest.raises(TpError, match="must be a list"):
        merge_settings({"permissions": {"allow": "Bash(*)"}}, force=False)


# --- hook session-start -------------------------------------------------------------------------


def test_session_brief_shows_doing_next_and_blocked() -> None:
    tasks = {
        "T-0001": make(
            "T-0001",
            status=Status.doing,
            verify="pytest -q",
            acceptance=["it works"],
            notes=[Note(ts=STAMP, text=f"note {n}") for n in range(5)],
        ),
        "T-0002": make("T-0002", priority=1),
        "T-0003": make("T-0003", status=Status.blocked, blocked_reason="needs creds"),
    }
    brief = session_brief(tasks)
    assert "### Doing: T-0001 Task T-0001" in brief
    assert "verify: `pytest -q`" in brief
    assert "- [ ] it works" in brief
    assert "note 4" in brief
    assert "note 1" not in brief, "only the last three notes"
    assert "### Next ready: T-0002 Task T-0002 (P1)" in brief
    assert "- T-0003: needs creds" in brief


def test_session_brief_is_capped() -> None:
    long = "x" * 300
    tasks = {
        f"T-{n:04d}": make(f"T-{n:04d}", status=Status.doing, acceptance=[long, long])
        for n in range(1, 10)
    }
    brief = session_brief(tasks)
    assert len(brief) <= BRIEF_LIMIT
    assert brief.endswith("run `tp status` for the rest)\n")


def test_session_start_prints_plain_markdown_even_in_json_mode(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    tp("add", "Ready one")
    monkeypatch.setenv("TP_JSON", "1")
    result = tp("hook", "session-start")
    assert result.code == 0
    assert result.out.startswith("## Task plan (tp)\n")
    assert "Next ready: T-0001" in result.out


def test_session_start_without_a_store_prints_nothing(tp: Runner) -> None:
    result = tp("hook", "session-start")
    assert (result.code, result.out) == (0, "")


# --- hook stop ----------------------------------------------------------------------------------


def _stop(root: Path, payload: object) -> tuple[int, str]:
    """Run `tp hook stop` with `payload` on stdin; return exit code and stderr."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    result = CliRunner().invoke(app, ["--root", str(root), "hook", "stop"], input=text)
    return result.exit_code, result.stderr


def test_stop_is_allowed_when_nothing_remains(tp: Runner, store_root: Path) -> None:
    del tp
    assert _stop(store_root, {"stop_hook_active": False})[0] == 0


def test_stop_is_blocked_while_a_task_is_ready(tp: Runner, store_root: Path) -> None:
    tp("add", "Ready")
    code, stderr = _stop(store_root, {"stop_hook_active": False, "session_id": "s"})
    assert code == 2
    assert "1 tasks remain (next is T-0001)" in stderr
    assert read_hook_state(store_root / ".plan" / ".hookstate").consecutive_blocks == 1


def test_stop_is_blocked_while_a_task_is_doing(tp: Runner, store_root: Path) -> None:
    tp("add", "Doing")
    tp("start", "T-0001")
    code, stderr = _stop(store_root, {})
    assert code == 2
    assert "continue T-0001" in stderr


def test_stop_is_allowed_when_everything_left_is_blocked(tp: Runner, store_root: Path) -> None:
    tp("add", "Stuck")
    tp("block", "T-0001", "--reason", "needs a human")
    assert _stop(store_root, {"stop_hook_active": False})[0] == 0


def test_consecutive_blocks_are_capped(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MAX_STOP_BLOCKS", "2")
    tp("add", "Ready")
    assert _stop(store_root, {"stop_hook_active": False})[0] == 2
    assert _stop(store_root, {"stop_hook_active": True})[0] == 2
    assert _stop(store_root, {"stop_hook_active": True})[0] == 0
    assert read_hook_state(store_root / ".plan" / ".hookstate").consecutive_blocks == 0
    assert _stop(store_root, {"stop_hook_active": False})[0] == 2


def test_a_fresh_stop_resets_the_count(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MAX_STOP_BLOCKS", "1")
    tp("add", "Ready")
    assert _stop(store_root, {"stop_hook_active": False})[0] == 2
    assert _stop(store_root, {"stop_hook_active": False})[0] == 2


def test_max_stop_blocks_zero_never_blocks(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MAX_STOP_BLOCKS", "0")
    tp("add", "Ready")
    assert _stop(store_root, {"stop_hook_active": False})[0] == 0


def test_stop_tolerates_bad_input_and_no_store(
    tmp_path: Path, tp: Runner, store_root: Path
) -> None:
    tp("add", "Ready")
    assert _stop(store_root, "not json")[0] == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _stop(empty, {})[0] == 0


def test_stop_decision_matrix() -> None:
    ready = {"T-0001": make("T-0001")}
    blocked = {"T-0001": make("T-0001", status=Status.blocked, blocked_reason="x")}
    fresh = HookState()
    assert stop_decision({}, stop_hook_active=False, state=fresh, max_blocks=5).allow
    assert stop_decision(blocked, stop_hook_active=False, state=fresh, max_blocks=5).allow
    first = stop_decision(ready, stop_hook_active=False, state=HookState(4), max_blocks=5)
    assert not first.allow
    assert first.state.consecutive_blocks == 1, "a fresh stop ignores the saved count"
    capped = stop_decision(ready, stop_hook_active=True, state=HookState(5), max_blocks=5)
    assert capped.allow
    assert capped.state.consecutive_blocks == 0


def test_the_skill_says_how_to_write_a_persons_task() -> None:
    skill = shipped_skill()["reference/owner.md"]
    for phrase in ("## Writing a person's task", "### Steps", "Sources:", "no-steps"):
        assert phrase in skill
    assert "person's task" in asset_text("claude-snippet.txt")


def test_the_skill_explains_replaced_by() -> None:
    skill = shipped_skill()["reference/planning.md"]
    assert "--replaced-by" in skill
    assert "cancelled-dependency" in skill


def test_the_loop_reconciles_on_e_unreconciled(tp: Runner, tmp_path: Path) -> None:
    tp("init", "--claude")
    loop = (tmp_path / "scripts" / "tp-loop.sh").read_text(encoding="utf-8")
    assert "E_UNRECONCILED" in loop
    assert "Run 'tp plan reconcile' and reconcile the plan" in loop
    assert "reference/reconcile.md" in loop
    assert 'then stop." \\\n' in loop


@pytest.mark.parametrize(
    "where",
    ["claude-snippet.txt", "tp-loop.sh", "skill", "session brief"],
)
def test_every_place_an_agent_learns_the_loop_teaches_the_same_one(where: str) -> None:
    if where == "skill":
        text = skill_text()
    elif where == "session brief":
        text = session_brief({})
    else:
        text = asset_text(where)
    steps = ("tp task next --start --brief", "tp task verify ID", "tp task done ID --fold-plan")
    positions = [text.find(step) for step in steps]
    assert -1 not in positions, (where, positions)
    assert positions == sorted(positions), "the steps come in the loop's order"
    assert "tp task start ID" not in text, "a second claim is never taught"
