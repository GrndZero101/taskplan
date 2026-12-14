"""Where the taskplan skill lives: in the repo (`project`) or once per host (`user`).

The skill is a directory of files (`skill_tree.py`), installed as `skills/taskplan/` in either
place. `tp init --claude --scope user` writes it under Claude Code's config directory
(`claude_config_dir`: `$CLAUDE_CONFIG_DIR`, else `~/.claude`), so one copy serves every repo on
the host and follows the installed `tp`; `remove_project_skill` then drops the repo's copy.
`skill_is_stale` tells the SessionStart hook which copy to compare with the installed version.
"""

import os
from collections.abc import Mapping
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Literal

from .skill_tree import SKILL_ENTRY, remove_tree, shipped_skill, tree_matches

SkillScope = Literal["project", "user"]
CLAUDE_CONFIG_ENV_VAR = "CLAUDE_CONFIG_DIR"
PROJECT_SKILL_DIR = ".claude/skills/taskplan"
USER_SKILL_DIR = "skills/taskplan"
PROJECT_SKILL = f"{PROJECT_SKILL_DIR}/{SKILL_ENTRY}"
USER_SKILL = f"{USER_SKILL_DIR}/{SKILL_ENTRY}"


def skill_text() -> str:
    """Return the skill's top file, `SKILL.md`, as shipped with this `tp`.

    Returns:
        The text of the packaged `skill/SKILL.md`.
    """
    return shipped_skill()[SKILL_ENTRY]


def claude_config_dir(environ: Mapping[str, str] = os.environ, home: Path | None = None) -> Path:
    """Return Claude Code's user config directory: `$CLAUDE_CONFIG_DIR`, else `~/.claude`.

    A leading `~` in the variable is expanded, since a settings file's `env` block reaches `tp`
    without a shell to expand it.

    Args:
        environ: The environment to read; replaced in tests.
        home: The home directory; the user's own when `None`.

    Returns:
        The config directory.
    """
    given = environ.get(CLAUDE_CONFIG_ENV_VAR)
    if not given:
        return (home if home is not None else Path.home()) / ".claude"
    path = Path(given)
    if path.parts[:1] != ("~",):
        return path
    base = home if home is not None else Path.home()
    return base.joinpath(*path.parts[1:])


def skill_dir(root: Path, scope: SkillScope, config_dir: Path) -> Path:
    """Return the directory the skill goes in for `scope`: under the repo `root`, or `config_dir`.

    Args:
        root: The repo root, used for the `project` scope.
        scope: `project` or `user`.
        config_dir: Claude Code's user config directory, used for the `user` scope.

    Returns:
        The skill's directory, `skills/taskplan`, which need not exist.
    """
    if scope == "user":
        return config_dir / USER_SKILL_DIR
    return root / PROJECT_SKILL_DIR


def skill_path(root: Path, scope: SkillScope, config_dir: Path) -> Path:
    """Return where the skill's top file, `SKILL.md`, goes for `scope`.

    Args:
        root: The repo root, used for the `project` scope.
        scope: `project` or `user`.
        config_dir: Claude Code's user config directory, used for the `user` scope.

    Returns:
        The path of `SKILL.md` in the skill's directory, which need not exist.
    """
    return skill_dir(root, scope, config_dir) / SKILL_ENTRY


def skill_is_stale(
    root: Path, scope: SkillScope, config_dir: Path, source: Traversable | None = None
) -> bool:
    """Return True when the copy `scope` names lags the installed `tp`.

    Every file is compared: a shipped file that differs or is missing makes the copy stale, and
    so does a file the copy holds that this `tp` no longer ships. A missing project copy is not
    stale (the repo may not use the skill); a missing user copy is, since a repo chose that scope
    and expects one.

    Args:
        root: The repo root, used for the `project` scope.
        scope: `project` or `user`.
        config_dir: Claude Code's user config directory, used for the `user` scope.
        source: The skill tree to compare with; the packaged one when `None`.

    Returns:
        Whether the copy differs from the shipped skill, or is a missing user copy.
    """
    directory = skill_dir(root, scope, config_dir)
    if not directory.is_dir():
        return scope == "user"
    return not tree_matches(directory, shipped_skill(source))


def remove_project_skill(root: Path) -> list[str]:
    """Delete the repo's copy of the skill: its whole directory, whatever it holds.

    Args:
        root: The repo root.

    Returns:
        Each deleted file's path relative to `root`, in POSIX form; empty when there was no copy.
    """
    removed = remove_tree(root / PROJECT_SKILL_DIR)
    names: list[str] = []
    for path in removed:
        names.append(path.relative_to(root).as_posix())
    return names
