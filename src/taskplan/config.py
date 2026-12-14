"""The tool's identity and its resolved configuration.

Every setting resolves in one order: command-line flag, then environment variable, then the
project's `.plan/config.toml` (`config_file.py`), then the field default. pydantic-settings does
the merge; `load_settings` passes only the flags actually given. Every caller passes the global
flags whole, as one `GlobalOptions`, so a global option added there reaches every command with no
edit to any of them. Why it is built this way: .claude/skills/python-cli-typer/reference/configuration.md.

Each field reads `TP_<FIELD>`, so `actor` is `TP_ACTOR`. The one exception is `json_mode`, read
from `TP_JSON` (a field named `json` would shadow a pydantic method); `env_var` knows this. A
variable set to the empty string counts as unset.

Two groups of settings:

- **Run settings** (`verbose`, `json_mode`, `quiet`, `root`, `project`, `icons`, `tree_lines`,
  `full`) take a global flag and a variable. `project` names a registered project (`registry.py`)
  in place of `root`; `icons` says which glyphs the terminal's font has, and `tree_lines` whether
  `tp tree` draws its branches. `full` makes `--json` print whole task objects, as 0.9.0 did,
  in place of lean ones (`commands/args.py`).
- **Project settings** (`PROJECT_FIELDS`) describe the store: id prefixes, the verify gate, the
  Stop hook, the board file kept in sync. They live in `.plan/config.toml` and may be overridden by a variable, but take no
  flag; a command flag such as `--timeout` overrides one for a single run.

No `.env` file is read, so a stray file in the working directory cannot change a test's outcome.
"""

import dataclasses
import os
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, TypedDict, get_args

from pydantic import AliasChoices, Field, SecretStr, ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import ErrorDetails
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from .config_file import ConfigFileError, ConfigFileSource
from .pathrules import PathRule
from .registry import NAME_PATTERN
from .signoffs import SignoffRule

PROG_NAME = "tp"
DIST_NAME = "taskplan"
ENV_PREFIX = "TP_"
JSON_ENV_VAR = "TP_JSON"
# Settings that describe the project's store rather than one run: no flag, read from the
# project's `.plan/config.toml` (or a variable). The config file may hold only these keys.
PROJECT_FIELDS: tuple[str, ...] = (
    "actor",
    "prefix",
    "milestone_prefix",
    "doc_prefix",
    "checkpoint_prefix",
    "verify_timeout",
    "verify_shell",
    "require_verify",
    "allow_skip_verify",
    "max_stop_blocks",
    "lock_timeout",
    "board_file",
    "board_notes",
    "approve_requires_tty",
    "commit_trailer",
    "main_ref",
    "verify_output",
    "claude_instructions_file",
    "claude_settings_file",
    "claude_stop_hook",
    "claude_loop_script",
    "claude_skill_scope",
    "features",
    "min_tp_version",
    "path_rules",
    "signoff_rules",
    "max_rounds",
    "brief_max_chars",
    "checkpoint_after_tags",
    "auto_checkpoint",
    "branch_template",
    "plan_commit_template",
    "preflight",
    "preflight_on_start",
    "preflight_allow_main",
    "run_prefix",
    "stats_meta_keys",
    "visibility",
    "require_parent",
)
# The template's name for settings without a flag; the wiring tests read it.
FILE_ONLY_FIELDS: tuple[str, ...] = PROJECT_FIELDS


class Icons(StrEnum):
    """The glyphs the terminal's font has: plain Unicode, Nerd Font icons, or ASCII only."""

    unicode = "unicode"
    nerd = "nerd"
    ascii = "ascii"


class SettingsError(ValueError):
    """A setting failed validation, or the config file could not be read. The message says where.

    `cli.main` reports it as `E_VALIDATION`, exit 1.
    """


class _Overrides(TypedDict, total=False):
    """The flags actually given. A key is present only when its flag was."""

    verbose: bool
    json_mode: bool
    quiet: bool
    root: Path
    project: str
    icons: Icons
    tree_lines: bool
    full: bool


class Settings(BaseSettings):
    """Every setting this tool reads, validated once at the boundary."""

    # `env_ignore_empty`: a variable set to "" counts as unset, so `TP_PROJECT=` cannot clash with
    # `--root` and `TP_VERBOSE=` is not an invalid boolean.
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, frozen=True, extra="forbid", env_ignore_empty=True
    )

    verbose: bool = False
    json_mode: bool = Field(default=False, validation_alias=AliasChoices("json_mode", JSON_ENV_VAR))
    quiet: bool = False
    root: Path | None = None
    project: str | None = Field(default=None, pattern=NAME_PATTERN)
    icons: Icons = Icons.unicode
    tree_lines: bool = False
    full: bool = False
    actor: str = Field(default="agent", min_length=1)
    prefix: str = Field(default="T", pattern=r"^[A-Z][A-Z0-9]*$")
    milestone_prefix: str = Field(default="M", pattern=r"^[A-Z][A-Z0-9]*$")
    doc_prefix: str = Field(default="D", pattern=r"^[A-Z][A-Z0-9]*$")
    checkpoint_prefix: str = Field(default="C", pattern=r"^[A-Z][A-Z0-9]*$")
    verify_timeout: float = Field(default=600.0, gt=0)
    verify_shell: str = Field(default="bash", min_length=1)
    require_verify: bool = True
    allow_skip_verify: bool = True
    max_stop_blocks: int = Field(default=5, ge=0)
    lock_timeout: float = Field(default=10.0, gt=0)
    # A board (such as TODO.md) kept in step with the store, relative to the repo root; "" is off.
    board_file: str = ""
    board_notes: Literal["all", "last", "none"] = "last"
    # `tp task approve`, and `tp task reopen` or `tp task cancel` of a checkpoint, refuse unless stdin is a terminal.
    approve_requires_tty: bool = True
    # The commit-message trailer naming a task (`Task: T-0012`), and the branch work lands on.
    commit_trailer: str = Field(default="Task", pattern=r"^[A-Za-z][A-Za-z0-9-]*$")
    main_ref: str = Field(default="main", min_length=1)
    # Where a verify run's output tail is kept: the store, `.plan/.verify/` (gitignored), or nowhere.
    verify_output: Literal["store", "local", "none"] = "store"
    # Where `tp init --claude` writes its snippet and settings, and which optional pieces it adds.
    claude_instructions_file: str = Field(default="CLAUDE.md", min_length=1)
    claude_settings_file: str = Field(default=".claude/settings.json", min_length=1)
    claude_stop_hook: bool = True
    claude_loop_script: bool = True
    # Where the skill goes: in the repo, or once per host under Claude Code's config directory.
    claude_skill_scope: Literal["project", "user"] = "project"
    # The registered features the store's data uses; tp keeps this line itself (`feature_line.py`).
    features: list[str] = Field(default_factory=list)
    # The oldest tp that may write to the store, such as "0.3.0"; "" sets no floor.
    min_tp_version: str = Field(default="", pattern=r"^(\d+(\.\d+)*)?$")
    # `[[path_rules]]`: protect paths from change, or tag a task by the paths it changed.
    path_rules: list[PathRule] = Field(default_factory=list)
    # `[[signoff_rules]]`: the roles that must sign off a task carrying a tag before it closes.
    signoff_rules: list[SignoffRule] = Field(default_factory=list)
    # Block a task once `tp task done` has refused it this many times on its merits; 0 is off.
    max_rounds: int = Field(default=0, ge=0)
    # The most characters of doc sections and doc bodies `tp task brief` includes.
    brief_max_chars: int = Field(default=40000, gt=0)
    # Work carrying one of these tags needs a checkpoint after it; `tp task done` may add it.
    checkpoint_after_tags: list[str] = Field(default_factory=list)
    auto_checkpoint: bool = False
    # `tp task start --branch` names the branch, and `--commit-plan` the commit, from these.
    branch_template: str = Field(default="task/{id}-{slug}", min_length=1)
    plan_commit_template: str = Field(default="chore(plan): close {id}", min_length=1)
    # `tp store preflight`: the project's own check commands, and when the built-in checks run.
    preflight: list[str] = Field(default_factory=list)
    preflight_on_start: bool = False
    preflight_allow_main: bool = False
    # Id prefix of runs, `R-0001`.
    run_prefix: str = Field(default="R", pattern=r"^[A-Z][A-Z0-9]*$")
    # Numeric `meta` keys `tp store stats` sums per group, such as tokens or cost.
    stats_meta_keys: list[str] = Field(default_factory=list)
    # Whether this store may name private projects in what it commits (`visibility.py`); 0.4.0.
    visibility: Literal["public", "private"] = "public"
    # Whether open items must sit under a milestone (`parents.py`); 0.7.0.
    require_parent: Literal["off", "new", "all"] = "off"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read flags, then the environment, then `.plan/config.toml`; skip `.env` and secrets.

        Args:
            settings_cls: The settings class the sources are for.
            init_settings: The source of the flags passed to the constructor.
            env_settings: The source of the environment variables.
            dotenv_settings: Unused: no `.env` file is read.
            file_secret_settings: Unused: no secrets directory is read.

        Returns:
            The sources in priority order: flags, environment, config file.
        """
        del dotenv_settings, file_secret_settings
        config_file = ConfigFileSource(settings_cls, allowed=PROJECT_FIELDS, cwd=Path.cwd())
        return init_settings, env_settings, config_file


# The settings a command aimed at another project still reads from the environment (`foreign.py`).
FOREIGN_ENV_FIELDS: tuple[str, ...] = (
    "verbose",
    "json_mode",
    "quiet",
    "root",
    "project",
    "actor",
    "icons",
    "tree_lines",
    "full",
)


class RunVariablesSource(PydanticBaseSettingsSource):
    """The environment, cut to `FOREIGN_ENV_FIELDS`: what `ForeignSettings` reads in its place."""

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        """Unused, but abstract: `__call__` reads every variable at once.

        Args:
            field: Unused.
            field_name: The name of the field, echoed back.

        Returns:
            A tuple of no value, the field name and `False`.
        """
        del field
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        """Return the value of each run variable that is set and not empty, as `env_ignore_empty`.

        Returns:
            The set run variables, by field name.
        """
        values: dict[str, Any] = {}
        for field in FOREIGN_ENV_FIELDS:
            value = os.environ.get(env_var(field))
            if value:
                values[field] = value
        return values


class ForeignSettings(Settings):
    """Settings for a command aimed at another project: the target's file decides its rules.

    Only `FOREIGN_ENV_FIELDS` are read from the environment, so a variable set for the caller's own
    project, such as `TP_REQUIRE_VERIFY=false`, cannot loosen the target's.
    """

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read flags, then the run variables only, then the target's `.plan/config.toml`.

        Args:
            settings_cls: The settings class the sources are for.
            init_settings: The source of the flags passed to the constructor.
            env_settings: Unused: replaced by `RunVariablesSource`.
            dotenv_settings: Unused: no `.env` file is read.
            file_secret_settings: Unused: no secrets directory is read.

        Returns:
            The sources in priority order: flags, run variables, config file.
        """
        del env_settings, dotenv_settings, file_secret_settings
        config_file = ConfigFileSource(settings_cls, allowed=PROJECT_FIELDS, cwd=Path.cwd())
        return init_settings, RunVariablesSource(settings_cls), config_file


def secret_fields() -> list[str]:
    """Return the settings typed `SecretStr`, which take no flag and are masked wherever shown.

    Returns:
        The field names, in declaration order.
    """
    names: list[str] = []
    for name, info in Settings.model_fields.items():
        if info.annotation is SecretStr or SecretStr in get_args(info.annotation):
            names.append(name)
    return names


def env_var(field: str) -> str:
    """Return the environment variable that sets `field`, e.g. `actor` -> `TP_ACTOR`.

    Args:
        field: The name of a setting.

    Returns:
        The variable's name: `TP_JSON` for `json_mode`, else the prefix and the name upper-cased.
    """
    if field == "json_mode":
        return JSON_ENV_VAR
    return f"{ENV_PREFIX}{field.upper()}"


def _describe(error: ErrorDetails, file_only: tuple[str, ...]) -> str:
    """Render one validation error as `field=value (--flag, VAR or the config file): reason`.

    A secret's value is masked. A project setting (named in `file_only`) offers no flag.

    Returns:
        One line naming the field, the rejected value, where it can be set and the reason.
    """
    field = str(error["loc"][0]) if error["loc"] else "settings"
    if field == JSON_ENV_VAR:
        field = "json_mode"
    if field in file_only:
        return f"{field}={error['input']!r} ({env_var(field)} or .plan/config.toml): {error['msg']}"
    if field in secret_fields():
        return f"{field}='**********' ({env_var(field)}): {error['msg']}"
    flag = "--json" if field == "json_mode" else f"--{field.replace('_', '-')}"
    return f"{field}={error['input']!r} ({flag} or {env_var(field)}): {error['msg']}"


@dataclasses.dataclass(frozen=True)
class GlobalOptions:
    """The global flags as given on the command line; `None` means not given.

    The app callback builds it and stores it on the context; each command passes it, whole, to
    `load_settings`. A global option is a field here, never a `load_settings` keyword.
    """

    verbose: bool | None = None
    json_mode: bool | None = None
    quiet: bool | None = None
    root: Path | None = None
    project: str | None = None
    icons: Icons | None = None
    tree_lines: bool | None = None
    full: bool | None = None


def _display_overrides(options: GlobalOptions) -> _Overrides:
    """Return the given flags that shape what is printed and how: `icons`, `tree_lines`, `full`."""
    given: _Overrides = {}
    if options.icons is not None:
        given["icons"] = options.icons
    if options.tree_lines is not None:
        given["tree_lines"] = options.tree_lines
    if options.full is not None:
        given["full"] = options.full
    return given


def _global_overrides(options: GlobalOptions) -> _Overrides:
    """Return the global flags that were given, as overrides."""
    given = _display_overrides(options)
    if options.verbose is not None:
        given["verbose"] = options.verbose
    if options.json_mode is not None:
        given["json_mode"] = options.json_mode
    if options.quiet is not None:
        given["quiet"] = options.quiet
    if options.root is not None:
        given["root"] = options.root
    if options.project is not None:
        given["project"] = options.project
    return given


def load_settings(options: GlobalOptions, *, foreign: bool = False) -> Settings:
    """Resolve settings from the given flags, then the environment, the config file and defaults.

    `options` is required, so a command cannot drop the global flags by omission: pass
    `global_options(ctx)`, or `GlobalOptions()` where there is no command line. With `foreign`,
    for a command aimed at another project, only the run variables are read from the environment.

    Args:
        options: The global flags as given on the command line.
        foreign: Whether the command is aimed at another project.

    Returns:
        The validated, frozen settings.

    Raises:
        SettingsError: When a value fails validation or the config file cannot be read.
    """
    given = _global_overrides(options)
    try:
        if foreign:
            return ForeignSettings(**given)
        return Settings(**given)
    except ValidationError as exc:
        problems = "; ".join(_describe(error, FILE_ONLY_FIELDS) for error in exc.errors())
        msg = f"invalid configuration: {problems}"
        raise SettingsError(msg) from exc
    except ConfigFileError as exc:
        msg = f"invalid configuration: {exc}"
        raise SettingsError(msg) from exc


if __name__ == "__main__":
    load_settings(GlobalOptions())
