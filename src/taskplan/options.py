"""Typer glue between the global flags and `Settings`, plus `Runtime`, what every command needs.

Every option that maps to a setting defaults to `None`, meaning "not given", and names its
environment variable in its help as `(env: NAME)`, built with `env_var`. The global options live
on the app callback; `argv.hoist_global_flags` lets them be typed after the command too. The
callback stores them in a `GlobalOptions`, and a command turns them into a `Runtime` with
`runtime(ctx)`: the resolved settings, the emitter for its output, and the store.

A qualified id such as `api:T-0012` aims one command at another project: the id arguments in
`commands/args.py` run `qualify_subject` as their callback, which strips the project and sets
`project` on that command's `GlobalOptions`, so `runtime(ctx)` then loads that project's settings
and store. Either way the root comes from `projects.settings_root`.

A command aimed at a store other than the current directory's is *foreign* (`foreign.py`):
`runtime` loads its settings reading only the run variables, the JSON envelope gains `target`,
and `Runtime.store` guards every write and stamps every event with the origin.

Why `None`, why not typer's `envvar=`: .claude/skills/python-cli-typer/reference/configuration.md.
"""

import dataclasses
import functools
import sys
from importlib import metadata
from pathlib import Path
from typing import Annotated

import typer
from loguru import logger

from .board_sync import board_sync
from .commits import CommitIndex, load_commit_index
from .compat import store_refusal
from .config import (
    DIST_NAME,
    PROG_NAME,
    GlobalOptions,
    Icons,
    Settings,
    env_var,
    load_settings,
)
from .creating import Prefixes
from .errors import ErrorCode, TpError
from .foreign import aimed_elsewhere, aimed_root, git_write_guard, ignored_variables, origin_name
from .output import Emitter
from .projects import (
    canonical_ref,
    project_name_for,
    project_root,
    settings_root,
    split_qualified,
)
from .registry import load_registry, registry_path
from .store import ForeignWrite, Store, resolve_root
from .waits import WaitContext


def global_options(ctx: typer.Context) -> GlobalOptions:
    """Return the global flags the app callback stored on `ctx` (sub-commands inherit `obj`).

    Args:
        ctx: The typer context of the running command.

    Returns:
        The `GlobalOptions` the app callback stored.

    Raises:
        TypeError: When the callback stored none, because the command is not on `cli.app`.
    """
    if isinstance(ctx.obj, GlobalOptions):
        return ctx.obj
    msg = f"no global options on the context (got {ctx.obj!r}); register commands on cli.app"
    raise TypeError(msg)


@dataclasses.dataclass(frozen=True)
class Runtime:
    """What a command needs: resolved settings, where to write output, and where it runs."""

    settings: Settings
    emitter: Emitter
    cwd: Path
    foreign: bool = False

    def given_root(self, *, require_store: bool = True) -> Path | None:
        """Return the root `--root` or `--project` names, or None when neither was given.

        Args:
            require_store: Whether the named root must already hold `.plan/`.

        Returns:
            The named repo root, or `None`.
        """
        return settings_root(self.settings.root, self.settings.project, require_store=require_store)

    def root(self) -> Path:
        """Return the repo root holding `.plan/`, or raise `E_NO_STORE`.

        Returns:
            The named root, or the nearest one at or above the working directory.
        """
        return resolve_root(self.given_root(), self.cwd)

    def store(self) -> Store:
        """Return the store, or raise `E_NO_STORE` when there is none.

        With `board_file` set, every write to it re-renders that board too.

        Returns:
            The store at the repo root, guarded for writes when the command is foreign.
        """
        root = self.root()
        sync = board_sync(root, self.settings.board_file, self.settings.board_notes)
        refusal = store_refusal(self.settings.features, self.settings.min_tp_version)
        foreign = self._foreign_write(root)
        return Store.at(
            root,
            lock_timeout=self.settings.lock_timeout,
            on_commit=sync,
            refusal=refusal,
            foreign=foreign,
        )

    def _foreign_write(self, root: Path) -> ForeignWrite | None:
        """Return the guard and origin for writes to `root`, when this command is foreign."""
        if not self.foreign:
            return None
        guard = functools.partial(git_write_guard, root, self.settings.main_ref)
        origin = origin_name(self.cwd, self.settings.visibility)
        return ForeignWrite(guard=guard, origin=origin)

    def wait_context(self) -> WaitContext:
        """Return what vetting a new wait needs: this store's project name and visibility.

        Returns:
            The registered name of this store's project, if any, and its visibility.
        """
        own = project_name_for(self.root(), load_registry(registry_path()))
        return WaitContext(own_project=own, visibility=self.settings.visibility)

    def commit_index(self) -> CommitIndex | None:
        """Return where tasks landed on `main_ref`, read from git; None outside a repository.

        Returns:
            The commits on `main_ref` naming each task in their trailer, or `None`.
        """
        return load_commit_index(
            self.root(), trailer=self.settings.commit_trailer, main_ref=self.settings.main_ref
        )

    def prefixes(self) -> Prefixes:
        """Return the id prefix for each kind of task, from settings.

        Returns:
            The task, milestone and checkpoint prefixes.
        """
        return Prefixes(
            task=self.settings.prefix,
            milestone=self.settings.milestone_prefix,
            checkpoint=self.settings.checkpoint_prefix,
        )


def output_is_json(options: GlobalOptions, settings: Settings) -> bool:
    """Return True for JSON output. An explicit `--quiet` outranks `TP_JSON`, not `--json`.

    Args:
        options: The global flags as given on the command line.
        settings: The resolved settings.

    Returns:
        Whether the command writes the JSON envelope.
    """
    if options.json_mode is None and options.quiet:
        return False
    return settings.json_mode


def runtime(ctx: typer.Context, cwd: Path | None = None) -> Runtime:
    """Resolve the settings from the global flags and return the command's `Runtime`.

    Args:
        ctx: The typer context of the running command.
        cwd: The working directory, or `None` for the process's.

    Returns:
        The command's `Runtime`.
    """
    return runtime_from_options(global_options(ctx), cwd)


def runtime_from_options(options: GlobalOptions, cwd: Path | None = None) -> Runtime:
    """Return the `Runtime` for `options`, as a command given those global flags would build it.

    The TUI calls this with `GlobalOptions(project=name)` to act on one registered project exactly
    as `tp --project name ...` would.

    Args:
        options: The global flags.
        cwd: The working directory, or `None` for the process's.

    Returns:
        The `Runtime`, foreign when the flags aim at another project.
    """
    where = cwd or Path.cwd()
    target = aimed_root(options.root, options.project)
    foreign = aimed_elsewhere(target, where)
    settings = load_settings(options, foreign=foreign)
    if foreign:
        for name in ignored_variables():
            logger.debug("aimed at another project, so {} is not read", name)
    emitter = Emitter(
        json_mode=output_is_json(options, settings),
        quiet=settings.quiet,
        target=_target(target, settings) if foreign else None,
    )
    return Runtime(settings=settings, emitter=emitter, cwd=where, foreign=foreign)


def _target(root: Path | None, settings: Settings) -> dict[str, str | None]:
    """Return the `target` member of a foreign command's JSON envelope."""
    return {"root": None if root is None else str(root), "project": settings.project}


def _aimed_at(options: GlobalOptions, project: str) -> GlobalOptions:
    """Return `options` aimed at `project`, refusing a `--project` or `--root` naming another.

    Raises:
        TpError: `E_USAGE` when `--project` or `--root` names a different project.
    """
    if options.project is not None and options.project != project:
        raise TpError(
            ErrorCode.E_USAGE,
            f"the id names project {project}, but --project names {options.project}",
            hint="drop --project, or the project prefix from the id",
        )
    if options.root is None:
        return dataclasses.replace(options, project=project)
    if project_root(project).resolve() != options.root.resolve():
        raise TpError(
            ErrorCode.E_USAGE,
            f"the id names project {project}, but --root names {options.root}",
            hint="drop --root, or the project prefix from the id",
        )
    return options


def qualify_subject(ctx: typer.Context, value: str | None) -> str | None:
    """Strip a project prefix from an id argument and aim this command at that project.

    The callback of the id arguments: `api:T-0012` returns `T-0012` and sets `project=api` on the
    command's global options. A bare id is returned unchanged.

    Args:
        ctx: The typer context of the running command.
        value: The id argument as given, or `None`.

    Returns:
        The id without its project prefix.
    """
    if value is None or ctx.resilient_parsing:
        return value
    value = canonical_ref(value)
    qualified = split_qualified(value)
    if qualified.project is None:
        return value
    ctx.obj = _aimed_at(global_options(ctx), qualified.project)
    return qualified.id


def qualify_subjects(ctx: typer.Context, values: list[str] | None) -> list[str] | None:
    """Strip project prefixes from a list of id arguments and aim the command at that project.

    The callback of `tp plan focus` and `tp plan unfocus`: every prefix must name the same project, since a
    command acts on one store. Bare ids are left as they are.

    Args:
        ctx: The typer context of the running command.
        values: The id arguments as given, or `None`.

    Returns:
        The ids without their project prefixes.

    Raises:
        TpError: `E_USAGE` when the prefixes name more than one project.
    """  # noqa: DOC502 - raised by qualify_ids
    if not values or ctx.resilient_parsing:
        return values
    return qualify_ids(ctx, values, "focus")


def qualify_ids(ctx: typer.Context, values: list[str], verb: str) -> list[str]:
    """Strip project prefixes from ids and aim the command at the one project they name.

    Every prefix must name the same project, since a command acts on one store. Bare ids are left
    as they are, each in full (`T-1` is `T-0001`).

    Args:
        ctx: The typer context of the running command.
        values: The ids as given.
        verb: What the command does, for the error: `focus`, `decide`.

    Returns:
        The ids without their project prefixes.

    Raises:
        TpError: `E_USAGE` when the prefixes name more than one project.
    """
    parts = [split_qualified(canonical_ref(value)) for value in values]
    projects = sorted({part.project for part in parts if part.project is not None})
    if len(projects) > 1:
        raise TpError(
            ErrorCode.E_USAGE,
            f"the ids name projects {', '.join(projects)}; {verb} one project at a time",
            details={"projects": projects},
            hint="run the command once per project",
        )
    if projects:
        ctx.obj = _aimed_at(global_options(ctx), projects[0])
    return [part.id for part in parts]


def expand_id(value: str | None) -> str | None:
    """Return an id option or argument with its id in full: `M-1` is `M-0001`.

    The callback of every parameter that names a record without aiming the command elsewhere,
    such as `--parent` or `--dep`. A project prefix stays where it is: `api:t-3` is `api:T-0003`.

    Args:
        value: The id as given, or `None`.

    Returns:
        The id with its number in full, or `None`.
    """
    return None if value is None else canonical_ref(value)


def expand_ids(values: list[str] | None) -> list[str] | None:
    """Return a list of ids, each in full; the callback of repeatable id options.

    Args:
        values: The ids as given, or `None`.

    Returns:
        Each id with its number in full, or `None`.
    """
    return None if values is None else [canonical_ref(value) for value in values]


def show_version(*, value: bool) -> None:
    """Print the installed version and stop, when `--version` was given.

    Args:
        value: Whether `--version` was given.

    Raises:
        Exit: After printing the version, to stop before any command runs.
    """
    if not value:
        return
    sys.stdout.write(f"{PROG_NAME} {metadata.version(DIST_NAME)}\n")
    raise typer.Exit


VerboseOption = Annotated[
    bool | None,
    typer.Option(
        "--verbose/--no-verbose",
        "-v",
        help=f"Log debug detail to stderr. (env: {env_var('verbose')})",
        show_default=False,
    ),
]

JsonOption = Annotated[
    bool | None,
    typer.Option(
        "--json/--no-json",
        help=f"Write one JSON object to stdout. (env: {env_var('json_mode')})",
        show_default=False,
    ),
]

QuietOption = Annotated[
    bool | None,
    typer.Option(
        "--quiet/--no-quiet",
        "-q",
        help=f"Print only ids and essentials; outranks TP_JSON. (env: {env_var('quiet')})",
        show_default=False,
    ),
]

IconsOption = Annotated[
    Icons | None,
    typer.Option(
        "--icons",
        help=(
            "Glyphs the terminal's font has: nerd for a Nerd Font, ascii for none."
            f" (env: {env_var('icons')})"
        ),
        show_default=False,
    ),
]

LinesOption = Annotated[
    bool | None,
    typer.Option(
        "--lines/--no-lines",
        help=f"Draw tp tree's branches, in the glyphs of --icons. (env: {env_var('tree_lines')})",
        show_default=False,
    ),
]

FullOption = Annotated[
    bool | None,
    typer.Option(
        "--full/--no-full",
        help=f"Print whole task objects in JSON, as 0.9.0 did. (env: {env_var('full')})",
        show_default=False,
    ),
]

RootOption = Annotated[
    Path | None,
    typer.Option(
        "--root",
        help=f"Repo root holding .plan/; found from the cwd if not given. (env: {env_var('root')})",
        show_default=False,
    ),
]

ProjectOption = Annotated[
    str | None,
    typer.Option(
        "--project",
        help=f"Registered project to act on, in place of --root. (env: {env_var('project')})",
        show_default=False,
    ),
]

VersionOption = Annotated[
    bool,
    typer.Option(
        "--version",
        callback=show_version,
        is_eager=True,
        help="Show the version and exit.",
    ),
]
