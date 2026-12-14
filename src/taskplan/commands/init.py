"""`tp init`: create the store, and with `--claude` the Claude Code integration.

Inside a git repository every form of it also installs `tp merge-file` as the plan files' merge
driver (`merge_install.install_merge_driver`), reported under `merge_driver`; outside one it
does not, and says nothing about it.

Where the integration writes comes from `--instructions-file`, `--settings-file`,
`--[no-]stop-hook`, `--[no-]loop-script` and `--scope` when given, else from the project's settings of the
same names (`claude_*`), else the defaults. Flags given are saved to `.plan/config.toml`
(`_save_choices`), so a later `tp init --claude --refresh` and the SessionStart staleness check
use them too. A choice equal to its default is removed from the file rather than written, which
keeps the file readable by a `tp` that predates the setting.
"""

from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..claude_setup import ClaudeChoices, ClaudeResult, install_claude, refresh_claude
from ..compat import store_refusal
from ..config import PROJECT_FIELDS, Settings
from ..errors import ErrorCode, TpError
from ..init_store import init_store, save_project_settings
from ..merge_install import install_merge_driver
from ..options import runtime
from ..project_refresh import claude_choices
from ..registry import load_registry, registry_path
from ..skill_scope import SkillScope
from ..store import StorePaths, find_root
from .projects import register_project

PrefixOption = Annotated[
    str | None,
    typer.Option("--prefix", help="Task id prefix, e.g. T for T-0001.", show_default=False),
]
ClaudeOption = Annotated[
    bool,
    typer.Option("--claude", help="Also add CLAUDE.md, skill, settings, hooks and loop script."),
]
ForceOption = Annotated[
    bool, typer.Option("--force", help="With --claude, overwrite files tp wrote before.")
]
RefreshOption = Annotated[
    bool,
    typer.Option(
        "--refresh",
        help=(
            "Update the skill and the instructions block to this tp's version, and add missing"
            " deny rules to the settings file (implies --claude)."
        ),
    ),
]
InstructionsFileOption = Annotated[
    Path | None,
    typer.Option(
        "--instructions-file",
        help="Write the snippet here instead of CLAUDE.md, e.g. .claude/rules/taskplan.md. Saved.",
        show_default=False,
    ),
]
SettingsFileOption = Annotated[
    Path | None,
    typer.Option(
        "--settings-file",
        help="Merge into this file instead of .claude/settings.json, e.g. .claude/settings.local.json. Saved.",
        show_default=False,
    ),
]
ScopeOption = Annotated[
    SkillScope | None,
    typer.Option(
        "--scope",
        help="Where the skill goes: project (this repo) or user (once per host, ~/.claude). Saved.",
        show_default=False,
    ),
]
StopHookOption = Annotated[
    bool | None,
    typer.Option(
        "--stop-hook/--no-stop-hook", help="Add tp's Stop hook. Saved.", show_default=False
    ),
]
RegisterOption = Annotated[
    str | None,
    typer.Option(
        "--register",
        help="Also add this root to the host's project registry under this name.",
        show_default=False,
    ),
]
GroupOption = Annotated[
    str | None,
    typer.Option("--group", help="With --register, the project's group.", show_default=False),
]
LoopScriptOption = Annotated[
    bool | None,
    typer.Option(
        "--loop-script/--no-loop-script",
        help="Write scripts/tp-loop.sh. Saved.",
        show_default=False,
    ),
]


def _repo_path(root: Path, given: Path, flag: str) -> str:
    """Return `given` as a `/`-separated path relative to `root`, refusing one outside it.

    Raises:
        TpError: `E_USAGE` when `given` is outside `root`.
    """
    target = given if given.is_absolute() else root / given
    resolved = target.resolve()
    if not resolved.is_relative_to(root):
        raise TpError(
            ErrorCode.E_USAGE,
            f"{flag} {given} is outside the repository {root}",
            hint="name a file inside the repository, relative to its root",
        )
    return resolved.relative_to(root).as_posix()


def _given_choices(
    root: Path,
    instructions_file: Path | None,
    settings_file: Path | None,
    *,
    stop_hook: bool | None,
    loop_script: bool | None,
) -> dict[str, object]:
    """Return the integration settings the flags gave, keyed by setting name."""
    given: dict[str, object] = {}
    if instructions_file is not None:
        path = _repo_path(root, instructions_file, "--instructions-file")
        given["claude_instructions_file"] = path
    if settings_file is not None:
        given["claude_settings_file"] = _repo_path(root, settings_file, "--settings-file")
    if stop_hook is not None:
        given["claude_stop_hook"] = stop_hook
    if loop_script is not None:
        given["claude_loop_script"] = loop_script
    return given


def _save_choices(root: Path, given: dict[str, object]) -> bool:
    """Return whether saving the choices the flags gave in `.plan/config.toml` changed the file."""
    defaults = {name: Settings.model_fields[name].default for name in given}
    return save_project_settings(StorePaths.for_root(root).config, given, defaults, PROJECT_FIELDS)


def _claude_files(
    root: Path, choices: ClaudeChoices, *, force: bool, refresh: bool
) -> ClaudeResult:
    """Return the result of installing the Claude Code integration.

    With `refresh`, only the parts tp owns are updated, and the settings file's deny rules.

    Raises:
        TpError: `E_USAGE` when both `refresh` and `force` are given.
    """
    if refresh and force:
        raise TpError(
            ErrorCode.E_USAGE,
            "pass --refresh or --force, not both",
            hint=(
                "--refresh updates the skill, the instructions block and the deny rules;"
                " --force also resets the rest"
            ),
        )
    if refresh:
        return refresh_claude(root, choices)
    return install_claude(root, choices, force=force)


def _register(root: Path, name: str, group: str | None) -> dict[str, object]:
    """Return the registry file and the path stored after adding `root` as `name`."""
    file = registry_path()
    register_project(root, name, group, file)
    entry = load_registry(file).projects[name]
    return {"registry": str(file), "name": name, "path": entry.path, "group": entry.group}


def _install_driver(root: Path, data: dict[str, object]) -> list[str]:
    """Return what installing the merge driver changed, recorded in `data`; none outside git."""
    driver = install_merge_driver(root)
    if driver is None:
        return []
    data["merge_driver"] = driver
    return driver.changed()


def init_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    prefix: PrefixOption = None,
    claude: ClaudeOption = False,
    force: ForceOption = False,
    refresh: RefreshOption = False,
    instructions_file: InstructionsFileOption = None,
    settings_file: SettingsFileOption = None,
    stop_hook: StopHookOption = None,
    loop_script: LoopScriptOption = None,
    scope: ScopeOption = None,
    register: RegisterOption = None,
    group: GroupOption = None,
) -> None:
    """Create .plan/ with config and empty files; safe to run again."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    root = (rt.given_root(require_store=False) or find_root(rt.cwd) or rt.cwd).resolve()
    given = _given_choices(
        root, instructions_file, settings_file, stop_hook=stop_hook, loop_script=loop_script
    )
    if scope is not None:
        given["claude_skill_scope"] = scope
    if given and not (claude or refresh):
        raise TpError(
            ErrorCode.E_USAGE,
            "the integration flags need --claude or --refresh",
            hint="tp init --claude --instructions-file .claude/rules/taskplan.md",
        )
    if group is not None and register is None:
        raise TpError(
            ErrorCode.E_USAGE,
            "--group needs --register",
            hint="tp init --register api --group services",
        )
    refusal = store_refusal(rt.settings.features, rt.settings.min_tp_version)
    if refusal is not None and StorePaths.for_root(root).plan_dir.is_dir():
        raise refusal
    result = init_store(root, prefix, PROJECT_FIELDS)
    if given and _save_choices(root, given):
        result.updated.append(StorePaths.for_root(root).config.relative_to(root).as_posix())
    data: dict[str, object] = {
        "root": result.root,
        "created": result.created,
        "updated": result.updated,
    }
    changed = [*result.created, *result.updated]
    changed.extend(_install_driver(root, data))
    if register is not None:
        data["registered"] = _register(root, register, group)
    if claude or refresh:
        choices = claude_choices(rt.settings, given)
        claude_result = _claude_files(root, choices, force=force, refresh=refresh)
        data["claude"] = claude_result
        changed.extend(claude_result.changed())
    summary = "\n".join(changed) if changed else "nothing to do; already initialized"
    rt.emitter.ok(data, Text(summary), brief=result.root)
