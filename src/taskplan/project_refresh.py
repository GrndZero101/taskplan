"""Run the Claude refresh (`tp init --claude --refresh`) in every registered project.

`tp projects refresh` calls `refresh_projects` with the registry's entry states. For each one,
`refresh_project` decides, in order:

1. Skipped: the entry's root cannot be resolved on this host, does not exist, or holds no
   `.plan/`. Nothing there to refresh, and nothing wrong with this host.
2. Failed: the project's settings do not load, its store needs a newer `tp`
   (`compat.store_refusal`), or the refresh itself raises (a settings file that is not JSON, a
   file that cannot be written). The project's own message is kept as the reason.
3. Otherwise `claude_setup.refresh_claude` runs with the project's saved choices
   (`claude_choices`, the same ones `tp init` falls back to), read with `foreign=True` so the
   caller's `TP_*` variables cannot steer another project. Changed when it wrote anything.

Nothing is committed: each repo's changes are left for that repo's own commit.
"""

import dataclasses
from pathlib import Path
from typing import Literal

from .claude_setup import ClaudeChoices, refresh_claude
from .compat import store_refusal
from .config import GlobalOptions, Settings, SettingsError, load_settings
from .errors import TpError
from .registry_check import EntryState

type Outcome = Literal["changed", "unchanged", "skipped", "failed"]


@dataclasses.dataclass(frozen=True)
class ProjectRefresh:
    """What refreshing one registered project did."""

    name: str
    root: str | None
    outcome: Outcome
    changed: list[str] = dataclasses.field(default_factory=list)
    reason: str | None = None


def claude_choices(settings: Settings, given: dict[str, object] | None = None) -> ClaudeChoices:
    """Return the integration choices: each value in `given`, else the project's saved setting.

    Args:
        settings: The project's settings, holding its saved `claude_*` choices.
        given: Choices from flags, keyed by setting name, which win over the saved ones.

    Returns:
        Where the integration writes, and which optional pieces it writes.
    """
    values: dict[str, object] = {
        "claude_instructions_file": settings.claude_instructions_file,
        "claude_settings_file": settings.claude_settings_file,
        "claude_stop_hook": settings.claude_stop_hook,
        "claude_loop_script": settings.claude_loop_script,
        "claude_skill_scope": settings.claude_skill_scope,
    }
    values.update(given or {})
    return ClaudeChoices(
        instructions_file=str(values["claude_instructions_file"]),
        settings_file=str(values["claude_settings_file"]),
        stop_hook=bool(values["claude_stop_hook"]),
        loop_script=bool(values["claude_loop_script"]),
        skill_scope="user" if values["claude_skill_scope"] == "user" else "project",
    )


def _skip_reason(state: EntryState) -> str | None:
    """Return why the entry has nothing to refresh on this host, or None when it has a store."""
    if state.root is None:
        return state.error or "its path does not resolve on this host"
    if not state.exists:
        return f"{state.root} does not exist on this host"
    if not state.available:
        return f"{state.root} holds no .plan/"
    return None


def _refresh_at(root: Path, config_dir: Path | None) -> list[str]:
    """Return the files refreshing the project at `root` changed; a refusal raises its TpError."""
    settings = load_settings(GlobalOptions(root=root), foreign=True)
    refusal = store_refusal(settings.features, settings.min_tp_version)
    if refusal is not None:
        raise refusal
    return refresh_claude(root, claude_choices(settings), config_dir=config_dir).changed()


def refresh_project(state: EntryState, config_dir: Path | None = None) -> ProjectRefresh:
    """Return what refreshing one registered project did; never raises for a project's fault.

    Args:
        state: The registry entry, as this host resolves it.
        config_dir: Claude Code's user config directory, for a user-scope skill; looked up when
            None.

    Returns:
        The project's outcome: changed (with the files), unchanged, skipped or failed (with why).
    """
    root = None if state.root is None else str(state.root)
    reason = _skip_reason(state)
    if reason is not None or state.root is None:
        return ProjectRefresh(state.name, root, "skipped", reason=reason)
    try:
        changed = _refresh_at(state.root, config_dir)
    except TpError as exc:
        return ProjectRefresh(state.name, root, "failed", reason=f"{exc.code}: {exc.message}")
    except (SettingsError, OSError) as exc:
        return ProjectRefresh(state.name, root, "failed", reason=str(exc))
    outcome: Outcome = "changed" if changed else "unchanged"
    return ProjectRefresh(state.name, root, outcome, changed=changed)


def refresh_projects(
    states: list[EntryState], config_dir: Path | None = None
) -> list[ProjectRefresh]:
    """Return the outcome of refreshing each entry in `states`, in order, past any failure.

    Args:
        states: The registry entries to refresh.
        config_dir: Claude Code's user config directory, for a user-scope skill.

    Returns:
        One outcome per entry.
    """
    return [refresh_project(state, config_dir) for state in states]
