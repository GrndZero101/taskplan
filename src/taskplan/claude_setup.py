"""`tp init --claude`: write or merge the Claude Code integration into a repo.

Four pieces, each merged rather than overwritten, so running it again changes nothing. Where the
first and third go, and whether the Stop hook and the fourth are written at all, is a
`ClaudeChoices`, which `tp init` builds from its flags and the project's saved settings:

1. The instructions file, `CLAUDE.md` by default — the task-tracking snippet, between marker
   comments, appended (`merge_claude_md`). A file tp creates starts with a heading above the
   block. A project whose `CLAUDE.md` belongs to a template names a file of its own instead, such
   as `.claude/rules/taskplan.md`, which then holds the heading and the block alone.
2. The skill, a directory of files (`skill_tree.py`), by `ClaudeChoices.skill_scope`
   (`skill_scope.py`): `.claude/skills/taskplan/` in the repo, or once per host under Claude
   Code's config directory, which also removes the repo's copy (`_write_skill`, which writes each
   file through `_write_tree`).
3. The settings file, `.claude/settings.json` by default — env vars, the `Bash(tp *)`
   permission, the deny rules that keep an agent from running `tp task approve` and `tp task reopen` (a
   checkpoint is a person's to close), and the SessionStart and Stop hooks, added beside whatever
   is there (`merge_settings`). `.claude/settings.local.json` is the usual alternative.
4. `scripts/tp-loop.sh` — the outer-loop script (`_write_file`), unless `loop_script` is off.

Hooks are added only on the first install, when none of tp's hooks is present: once one is, a
missing one was removed on purpose (`_add_hooks`). `--force` adds them back. With `stop_hook` off,
tp's Stop hook is never added, for a project that has its own.

`--force` replaces the snippet block, the skill and the script with the current versions, resets
the two env vars and restores the hooks; it never removes anything else from the settings file.
Replacing the skill also deletes any file under `skills/taskplan/` that this tp does not ship,
and nothing outside that directory.

`refresh_claude` (`tp init --claude --refresh`) updates what tp owns outright, the snippet
block and the skill (wherever its scope puts it), to the installed version, and adds any deny rule
the settings file lacks (`merge_deny_rules`): after upgrading tp, it is how a repo catches up. It
removes no rule, leaves env vars, the permission and hooks as they are, creates no settings file,
and leaves the loop script alone. `integration_is_stale` lets the SessionStart hook say when that
is due.
"""

import dataclasses
import json
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from .errors import ErrorCode, TpError
from .skill_scope import (
    PROJECT_SKILL_DIR,
    SkillScope,
    claude_config_dir,
    remove_project_skill,
    skill_dir,
    skill_is_stale,
)
from .skill_tree import entry_path, prune_empty_dirs, shipped_skill, stray_files

BEGIN_MARKER = "<!-- taskplan:begin -->"
END_MARKER = "<!-- taskplan:end -->"
# The first line of an instructions file tp creates: a linter wants a heading there.
FILE_HEADING = "# Project instructions"
PERMISSION = "Bash(tp *)"
# What only a person may do: close or reopen a checkpoint, and lift a path rule's protection.
# Each under its old top-level name and its `tp task` form (D-0001): the task form is denied
# before the command moves, and the old one while it lives on as an alias.
#
# Claude Code matches a Bash rule against the command as written, a `*` standing for any text,
# spaces included; a trailing ` *` also matches the bare command. So `tp task approve *` misses
# `tp --json task approve T-1`: tp takes its global options anywhere. The `tp -* ...` rules catch a
# guarded verb behind any leading option, its `tp task` form too; anchoring on the `-` keeps them
# off `tp task note ID "...approve..."`. `--allow-path=PATH` gets rules of its own, since `* --allow-path
# *` wants a space after the flag. A rule never stops `bash -c "tp task approve ..."`; the terminal
# check in tp itself (`terminal.py`) is what holds there.
DENIED = (
    "Bash(tp approve *)",
    "Bash(tp reopen *)",
    "Bash(tp edit * --allow-path *)",
    "Bash(tp add * --allow-path *)",
    "Bash(tp unblock * --reset-rounds*)",
    "Bash(tp task approve *)",
    "Bash(tp task reopen *)",
    "Bash(tp task edit * --allow-path *)",
    "Bash(tp task add * --allow-path *)",
    "Bash(tp task unblock * --reset-rounds*)",
    "Bash(tp edit * --allow-path=*)",
    "Bash(tp add * --allow-path=*)",
    "Bash(tp task edit * --allow-path=*)",
    "Bash(tp task add * --allow-path=*)",
    "Bash(tp -* approve *)",
    "Bash(tp -* approve)",
    "Bash(tp -* reopen *)",
    "Bash(tp -* reopen)",
    "Bash(tp -* edit * --allow-path*)",
    "Bash(tp -* add * --allow-path*)",
    "Bash(tp -* unblock * --reset-rounds*)",
)
ENV_DEFAULTS = {"TP_JSON": "1", "TP_ACTOR": "claude"}
SESSION_START = ("SessionStart", "session-start")
STOP = ("Stop", "stop")
LOOP_SCRIPT_PATH = "scripts/tp-loop.sh"


@dataclasses.dataclass(frozen=True)
class ClaudeChoices:
    """Where the integration writes, and which optional pieces it writes; paths repo-relative."""

    instructions_file: str = "CLAUDE.md"
    settings_file: str = ".claude/settings.json"
    stop_hook: bool = True
    loop_script: bool = True
    skill_scope: SkillScope = "project"

    def hooks(self) -> list[tuple[str, str]]:
        """Return tp's hooks to install, as `(event, tp hook subcommand)` pairs.

        Returns:
            The session-start hook, plus the stop hook when `stop_hook` is set.
        """
        return [SESSION_START, STOP] if self.stop_hook else [SESSION_START]


@dataclasses.dataclass
class ClaudeResult:
    """Which files `install_claude` created, updated, or left alone."""

    created: list[str] = dataclasses.field(default_factory=list)
    updated: list[str] = dataclasses.field(default_factory=list)
    unchanged: list[str] = dataclasses.field(default_factory=list)
    removed: list[str] = dataclasses.field(default_factory=list)

    def changed(self) -> list[str]:
        """Return every file that was created or updated, then each removed one marked so.

        Returns:
            The created and updated names, then `removed: <name>` for each removed file.
        """
        removed = [f"removed: {name}" for name in self.removed]
        return [*self.created, *self.updated, *removed]

    def extend(self, other: ClaudeResult) -> None:
        """Append what `other` recorded to this result, list by list.

        Args:
            other: The result of one piece of the integration.
        """
        self.created.extend(other.created)
        self.updated.extend(other.updated)
        self.unchanged.extend(other.unchanged)
        self.removed.extend(other.removed)


def asset_text(name: str) -> str:
    """Return the text of a file shipped in `taskplan/assets`.

    Args:
        name: The file's name inside `taskplan/assets`.

    Returns:
        The file's text.
    """
    return (resources.files("taskplan") / "assets" / name).read_text(encoding="utf-8")


def snippet_block() -> str:
    """Return the CLAUDE.md snippet wrapped in its marker comments.

    Returns:
        The snippet between `BEGIN_MARKER` and `END_MARKER`, ending in a newline.
    """
    return f"{BEGIN_MARKER}\n{asset_text('claude-snippet.txt').strip()}\n{END_MARKER}\n"


def _current_block(existing: str) -> str | None:
    """Return the marked block in `existing`, with its newline, or None when there is none."""
    start = existing.find(BEGIN_MARKER)
    end = existing.find(END_MARKER)
    if start == -1 or end == -1:
        return None
    return existing[start : end + len(END_MARKER)] + "\n"


def merge_claude_md(existing: str | None, *, force: bool) -> str | None:
    """Return the new text of the instructions file, or None when it needs no change.

    A new or empty file gets `FILE_HEADING` above the block, so a markdown linter's
    first-line-heading rule passes; the heading sits outside the markers, so nothing replaces it.

    Args:
        existing: The file's current text, or `None` when it does not exist.
        force: Replace a block that differs from the current snippet.

    Returns:
        The text to write, or `None` when the file needs no change.
    """
    block = snippet_block()
    if existing is None or not existing.strip():
        return f"{FILE_HEADING}\n\n{block}"
    current = _current_block(existing)
    if current is None:
        return existing + _separator(existing) + block
    if not force or current == block:
        return None
    start = existing.find(BEGIN_MARKER)
    end = existing.find(END_MARKER)
    tail = existing[end + len(END_MARKER) :].removeprefix("\n")
    return existing[:start] + block + tail


def _hook_entry(subcommand: str) -> dict[str, Any]:
    """Return the settings hook group that runs `tp hook <subcommand>`, in exec form."""
    return {"hooks": [{"type": "command", "command": "tp", "args": ["hook", subcommand]}]}


def _has_hook(groups: list[Any], subcommand: str) -> bool:
    """Return True when a hook group already runs `tp hook <subcommand>`, in either form."""
    for group in groups:
        hooks = group.get("hooks", []) if isinstance(group, dict) else []
        for hook in hooks:
            if not isinstance(hook, dict):
                continue
            exec_form = hook.get("command") == "tp" and hook.get("args") == ["hook", subcommand]
            shell_form = hook.get("command") == f"tp hook {subcommand}"
            if exec_form or shell_form:
                return True
    return False


def _section(settings: dict[str, Any], key: str, kind: type) -> Any:  # noqa: ANN401 - JSON value
    """Return `settings[key]`, creating it as an empty `kind` when absent; reject a wrong type.

    Raises:
        TpError: `E_VALIDATION` when the existing value is not a `kind`.
    """
    value = settings.setdefault(key, kind())
    if not isinstance(value, kind):
        msg = f"settings file: `{key}` must be a {kind.__name__}"
        raise TpError(ErrorCode.E_VALIDATION, msg, hint="fix the file by hand, then rerun")
    return value


def merge_settings(
    settings: dict[str, Any], *, force: bool, choices: ClaudeChoices | None = None
) -> dict[str, Any]:
    """Return `settings` with tp's env vars, permission, deny rules and hooks added.

    Args:
        settings: The parsed settings file; left unchanged.
        force: Overwrite env vars that differ, and add hooks that are only partly installed.
        choices: Which hooks to install; defaults to `ClaudeChoices()`.

    Returns:
        A merged copy of `settings`.
    """
    chosen = choices or ClaudeChoices()
    merged = json.loads(json.dumps(settings))
    env = _section(merged, "env", dict)
    for key, value in ENV_DEFAULTS.items():
        if force or key not in env:
            env[key] = value
    permissions = _section(merged, "permissions", dict)
    allow = _section(permissions, "allow", list)
    if PERMISSION not in allow:
        allow.append(PERMISSION)
    _add_deny_rules(permissions)
    _add_hooks(_section(merged, "hooks", dict), chosen.hooks(), force=force)
    return merged


def merge_deny_rules(settings: dict[str, Any]) -> dict[str, Any]:
    """Return `settings` with each `DENIED` rule it lacks added to `permissions.deny`.

    Args:
        settings: The parsed settings file; left unchanged.

    Returns:
        A copy of `settings` whose deny list keeps its own rules, in order, then the missing ones.
    """
    merged = json.loads(json.dumps(settings))
    _add_deny_rules(_section(merged, "permissions", dict))
    return merged


def _add_deny_rules(permissions: dict[str, Any]) -> None:
    """Append each `DENIED` rule missing from `permissions.deny`, after the rules already there."""
    deny = _section(permissions, "deny", list)
    deny.extend(rule for rule in DENIED if rule not in deny)


def _hook_groups(hooks: dict[str, Any], event: str) -> list[Any]:
    """Return the hook groups for `event`, or [] when it has none; creates nothing."""
    if event not in hooks:
        return []
    return _section(hooks, event, list)


def _add_hooks(hooks: dict[str, Any], wanted: list[tuple[str, str]], *, force: bool) -> None:
    """Add the `wanted` hooks that are missing: all of them on a first install, or with `force`."""
    missing: list[tuple[str, str]] = []
    for event, subcommand in wanted:
        if not _has_hook(_hook_groups(hooks, event), subcommand):
            missing.append((event, subcommand))
    first_install = len(missing) == len(wanted)
    if not (first_install or force):
        return
    for event, subcommand in missing:
        _section(hooks, event, list).append(_hook_entry(subcommand))


def _read_settings(path: Path) -> dict[str, Any]:
    """Return the parsed settings file, or an empty mapping when it does not exist.

    Raises:
        TpError: `E_VALIDATION` when the file is not valid JSON or not a JSON object.
    """
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        msg = f"{path} is not valid JSON: {exc}"
        raise TpError(ErrorCode.E_VALIDATION, msg, hint="fix the file by hand, then rerun") from exc
    if not isinstance(loaded, dict):
        raise TpError(ErrorCode.E_VALIDATION, f"{path} must hold a JSON object")
    return loaded


def _record(result: ClaudeResult, name: str, *, existed: bool, changed: bool) -> None:
    """Note what happened to one file."""
    if not changed:
        result.unchanged.append(name)
    elif existed:
        result.updated.append(name)
    else:
        result.created.append(name)


def _write_file(root: Path, name: str, content: str, result: ClaudeResult, *, force: bool) -> Path:
    """Return the path after writing `content` to `root/name` if missing, or differing with `force`."""
    return _write_text(root / name, name, content, result, force=force)


def _write_text(path: Path, name: str, content: str, result: ClaudeResult, *, force: bool) -> Path:
    """Return `path` after writing `content` there, recorded as `name`, if missing or forced."""
    existed = path.exists()
    current = path.read_text(encoding="utf-8") if existed else None
    changed = current != content and (force or not existed)
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    _record(result, name, existed=existed, changed=changed)
    return path


def _merge_settings_file(
    root: Path, choices: ClaudeChoices, result: ClaudeResult, *, force: bool
) -> None:
    """Merge tp's entries into the chosen settings file, creating it if needed."""
    path = root / choices.settings_file
    existed = path.exists()
    current = _read_settings(path)
    merged = merge_settings(current, force=force, choices=choices)
    changed = merged != current or not existed
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
    _record(result, choices.settings_file, existed=existed, changed=changed)


def _refresh_deny_rules(root: Path, choices: ClaudeChoices, result: ClaudeResult) -> None:
    """Add the missing deny rules to the chosen settings file; one that does not exist is skipped."""
    path = root / choices.settings_file
    if not path.exists():
        return
    current = _read_settings(path)
    merged = merge_deny_rules(current)
    changed = merged != current
    if changed:
        text = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
    _record(result, choices.settings_file, existed=True, changed=changed)


def _separator(existing: str) -> str:
    """Return what goes between existing text and an appended block: one blank line."""
    if not existing or existing.endswith("\n\n"):
        return ""
    return "\n" if existing.endswith("\n") else "\n\n"


def _write_instructions(root: Path, name: str, result: ClaudeResult, *, force: bool) -> None:
    """Add the snippet block to the instructions file, or with `force` replace it."""
    path = root / name
    existing = path.read_text(encoding="utf-8") if path.exists() else None
    merged = merge_claude_md(existing, force=force)
    if merged is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(merged, encoding="utf-8", newline="\n")
    _record(result, name, existed=existing is not None, changed=merged is not None)


def _entry_name(path: Path, root: Path | None) -> str:
    """Return how a result names `path`: relative to `root` in POSIX form, or absolute if None."""
    return str(path) if root is None else path.relative_to(root).as_posix()


def _write_tree(
    directory: Path, files: dict[str, str], result: ClaudeResult, *, force: bool, root: Path | None
) -> None:
    """Write each file of the skill tree under `directory`, as `_write_text` would one file.

    With `force`, also delete every file under `directory` the tree does not name, then any
    directory that leaves empty; nothing outside `directory` is touched. Each file is recorded
    relative to `root`, or by its absolute path when `root` is None.
    """
    for name, text in files.items():
        path = entry_path(directory, name)
        _write_text(path, _entry_name(path, root), text, result, force=force)
    if not force:
        return
    for path in stray_files(directory, files):
        path.unlink()
        result.removed.append(_entry_name(path, root))
    prune_empty_dirs(directory)


def _write_skill(
    root: Path,
    scope: SkillScope,
    *,
    force: bool,
    config_dir: Path | None,
    source: Traversable | None,
) -> ClaudeResult:
    """Return what writing the skill tree where `scope` puts it did.

    A user-scope write also removes the repo's copy. A user-scope copy is always brought up to this `tp`'s version, since it replaces the repo's
    copy rather than adding to it, and is recorded by its absolute path, being outside the repo.
    `config_dir` is looked up only then, so a project-scope repo never needs a home directory.
    `source` is the tree to install, the packaged one when None.
    """
    files = shipped_skill(source)
    result = ClaudeResult()
    if scope == "project":
        _write_tree(root / PROJECT_SKILL_DIR, files, result, force=force, root=root)
        return result
    config = config_dir if config_dir is not None else claude_config_dir()
    _write_tree(skill_dir(root, scope, config), files, result, force=True, root=None)
    result.removed.extend(remove_project_skill(root))
    return result


def refresh_claude(
    root: Path,
    choices: ClaudeChoices | None = None,
    config_dir: Path | None = None,
    source: Traversable | None = None,
) -> ClaudeResult:
    """Bring the snippet block and the skill up to the installed version, and add missing deny rules.

    The skill's whole tree is replaced: a file under `skills/taskplan/` that this `tp` does not
    ship is deleted. The settings file, when it exists, gains each `DENIED` rule it lacks and
    nothing else: no rule is removed, and env vars, the permission and hooks are left as they are.

    Args:
        root: The repo root.
        choices: Where the integration writes; defaults to `ClaudeChoices()`.
        config_dir: Claude Code's user config directory, used only by a user-scope skill.
        source: The skill tree to install; the one packaged with this `tp` when `None`.

    Returns:
        Which files were created, updated, left alone or removed.
    """
    chosen = choices or ClaudeChoices()
    result = ClaudeResult()
    _write_instructions(root, chosen.instructions_file, result, force=True)
    skill = _write_skill(root, chosen.skill_scope, force=True, config_dir=config_dir, source=source)
    result.extend(skill)
    _refresh_deny_rules(root, chosen, result)
    return result


def block_is_stale(root: Path, instructions_file: str) -> bool:
    """Return True when the instructions file holds tp's block and it differs from the current.

    Args:
        root: The repo root.
        instructions_file: The instructions file, relative to `root`.

    Returns:
        `True` when the file has tp's block and it is out of date.
    """
    path = root / instructions_file
    if not path.is_file():
        return False
    current = _current_block(path.read_text(encoding="utf-8"))
    return current is not None and current != snippet_block()


def integration_is_stale(
    root: Path,
    instructions_file: str,
    skill_scope: SkillScope = "project",
    config_dir: Path | None = None,
    source: Traversable | None = None,
) -> bool:
    """Return True when the skill `skill_scope` names, or the instructions block, lags `tp`.

    Args:
        root: The repo root.
        instructions_file: The instructions file, relative to `root`.
        skill_scope: Where the skill is installed.
        config_dir: Claude Code's user config directory, read for a user-scope skill.
        source: The skill tree to compare with; the one packaged with this `tp` when `None`.

    Returns:
        `True` when either the block or the skill is out of date.
    """
    if block_is_stale(root, instructions_file):
        return True
    if skill_scope == "project":
        return skill_is_stale(root, skill_scope, root, source)
    config = config_dir if config_dir is not None else claude_config_dir()
    return skill_is_stale(root, skill_scope, config, source)


def install_claude(
    root: Path,
    choices: ClaudeChoices | None = None,
    *,
    force: bool = False,
    config_dir: Path | None = None,
    source: Traversable | None = None,
) -> ClaudeResult:
    """Write or merge the integration files under the repo root `root`.

    `config_dir` is Claude Code's user config directory, used only by a user-scope skill.

    Args:
        root: The repo root.
        choices: Where the integration writes; defaults to `ClaudeChoices()`.
        force: Replace files that differ from what tp ships, and delete a file under
            `skills/taskplan/` that it does not ship.
        config_dir: Claude Code's user config directory, used only by a user-scope skill.
        source: The skill tree to install; the one packaged with this `tp` when `None`.

    Returns:
        Which files were created, updated, left alone or removed.
    """
    chosen = choices or ClaudeChoices()
    result = ClaudeResult()
    _write_instructions(root, chosen.instructions_file, result, force=force)
    skill = _write_skill(
        root, chosen.skill_scope, force=force, config_dir=config_dir, source=source
    )
    result.extend(skill)
    _merge_settings_file(root, chosen, result, force=force)
    if chosen.loop_script:
        script = _write_file(root, LOOP_SCRIPT_PATH, asset_text("tp-loop.sh"), result, force=force)
        script.chmod(0o755)
    return result
