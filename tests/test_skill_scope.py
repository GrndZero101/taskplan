"""Where the taskplan skill lives for each scope, and when a copy is stale."""

from importlib import resources
from pathlib import Path

import pytest

from taskplan.skill_scope import (
    PROJECT_SKILL,
    PROJECT_SKILL_DIR,
    SkillScope,
    claude_config_dir,
    remove_project_skill,
    skill_dir,
    skill_is_stale,
    skill_path,
    skill_text,
)
from taskplan.skill_tree import shipped_skill

EXTRA = "reference/extra.md"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a skill tree of two files, the second in a subdirectory, standing in for the wheel's."""
    top = tmp_path / "source"
    (top / "reference").mkdir(parents=True)
    (top / "SKILL.md").write_text("---\nname: taskplan\n---\n", encoding="utf-8")
    (top / "reference" / "extra.md").write_text("# Extra\n", encoding="utf-8")
    return top


def _install(directory: Path, files: dict[str, str]) -> None:
    """Write `files` under `directory`, as an installer would."""
    for name, text in files.items():
        path = directory.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_config_dir_prefers_env(tmp_path: Path) -> None:
    given = tmp_path / "custom"
    assert claude_config_dir({"CLAUDE_CONFIG_DIR": str(given)}, home=tmp_path) == given


def test_config_dir_expands_a_tilde(tmp_path: Path) -> None:
    given = claude_config_dir({"CLAUDE_CONFIG_DIR": "~/elsewhere"}, home=tmp_path)
    assert given == tmp_path / "elsewhere"


def test_config_dir_defaults_to_home_dot_claude(tmp_path: Path) -> None:
    assert claude_config_dir({}, home=tmp_path) == tmp_path / ".claude"


def test_user_path_is_under_config_dir(tmp_path: Path) -> None:
    config = tmp_path / "cfg"
    expected = config / "skills" / "taskplan" / "SKILL.md"
    assert skill_path(tmp_path / "repo", "user", config) == expected
    assert skill_path(tmp_path / "repo", "project", config) == tmp_path / "repo" / PROJECT_SKILL


def test_skill_dir_holds_the_skill_file(tmp_path: Path) -> None:
    config = tmp_path / "cfg"
    assert skill_dir(tmp_path, "user", config) == config / "skills" / "taskplan"
    assert skill_dir(tmp_path, "project", config) == tmp_path / ".claude" / "skills" / "taskplan"
    for scope in ("user", "project"):
        assert skill_path(tmp_path, scope, config).parent == skill_dir(tmp_path, scope, config)


def test_shipped_skill_reads_every_file_in_the_tree(source: Path) -> None:
    files = shipped_skill(source)
    assert list(files) == ["SKILL.md", EXTRA]
    assert files[EXTRA] == "# Extra\n"


def test_shipped_skill_defaults_to_the_packaged_tree() -> None:
    packaged = Path(str(resources.files("taskplan") / "assets" / "skill"))
    on_disk = sorted(path.relative_to(packaged).as_posix() for path in packaged.rglob("*.md"))
    assert sorted(shipped_skill()) == on_disk
    assert shipped_skill()["SKILL.md"] == skill_text()
    assert skill_text().startswith("---\nname: taskplan\n")


def test_project_skill_absent_is_not_stale(tmp_path: Path) -> None:
    assert not skill_is_stale(tmp_path, "project", tmp_path / "cfg")


def test_user_skill_absent_is_stale(tmp_path: Path) -> None:
    assert skill_is_stale(tmp_path, "user", tmp_path / "cfg")
    path = skill_path(tmp_path, "user", tmp_path / "cfg")
    path.parent.mkdir(parents=True)
    path.write_text(skill_text(), encoding="utf-8")
    assert skill_is_stale(tmp_path, "user", tmp_path / "cfg"), "the references are missing"
    _install(path.parent, shipped_skill())
    assert not skill_is_stale(tmp_path, "user", tmp_path / "cfg")
    path.write_text("an older skill\n", encoding="utf-8")
    assert skill_is_stale(tmp_path, "user", tmp_path / "cfg")


@pytest.mark.parametrize("scope", ["project", "user"])
def test_stale_when_any_shipped_file_differs_or_is_missing(
    tmp_path: Path, source: Path, scope: SkillScope
) -> None:
    config = tmp_path / "cfg"
    directory = skill_dir(tmp_path, scope, config)
    _install(directory, shipped_skill(source))
    assert not skill_is_stale(tmp_path, scope, config, source)
    extra = directory / "reference" / "extra.md"
    extra.write_text("# Older\n", encoding="utf-8")
    assert skill_is_stale(tmp_path, scope, config, source)
    extra.unlink()
    assert skill_is_stale(tmp_path, scope, config, source)


def test_stale_when_the_copy_holds_a_file_tp_does_not_ship(tmp_path: Path, source: Path) -> None:
    directory = tmp_path / PROJECT_SKILL_DIR
    _install(directory, shipped_skill(source))
    (directory / "reference" / "dropped.md").write_text("old\n", encoding="utf-8")
    assert skill_is_stale(tmp_path, "project", tmp_path / "cfg", source)


def test_remove_drops_the_whole_directory(tmp_path: Path) -> None:
    skill = tmp_path / PROJECT_SKILL
    skill.parent.mkdir(parents=True)
    skill.write_text("x\n", encoding="utf-8")
    other = skill.parent / "notes.md"
    other.write_text("mine\n", encoding="utf-8")
    neighbour = tmp_path / ".claude" / "skills" / "other" / "SKILL.md"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_text("not tp's\n", encoding="utf-8")
    assert remove_project_skill(tmp_path)
    assert not skill.exists()
    assert not other.exists()
    assert not skill.parent.exists()
    assert neighbour.read_text(encoding="utf-8") == "not tp's\n"


def test_remove_drops_the_emptied_dir(tmp_path: Path) -> None:
    skill = tmp_path / PROJECT_SKILL
    skill.parent.mkdir(parents=True)
    skill.write_text("x\n", encoding="utf-8")
    assert remove_project_skill(tmp_path)
    assert not skill.parent.exists()


def test_remove_names_every_file_of_a_tree(tmp_path: Path, source: Path) -> None:
    _install(tmp_path / PROJECT_SKILL_DIR, shipped_skill(source))
    removed = remove_project_skill(tmp_path)
    assert removed == [PROJECT_SKILL, f"{PROJECT_SKILL_DIR}/{EXTRA}"]
    assert not (tmp_path / PROJECT_SKILL_DIR).exists()
    assert (tmp_path / ".claude" / "skills").is_dir()


def test_remove_without_copy_returns_false(tmp_path: Path) -> None:
    assert not remove_project_skill(tmp_path)
