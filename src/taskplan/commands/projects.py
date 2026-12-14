"""`tp projects list|add|rm|base|check|refresh|sync`: this host's registry of the projects `tp` can reach.

Every command finds the file with `registry.registry_path` and changes it only through
`registry.update_registry`. `add` resolves PATH against the current directory and stores it with
`registry.stored_path`: relative to the base root when it lies under it, else absolute. `list`,
`check` and `refresh` resolve every entry with `registry_check.entry_states`; `refresh` hands
them to `project_refresh.refresh_projects`; `sync` hands them to `project_sync.sync_projects`.
"""

import dataclasses
import functools
import os
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table
from rich.text import Text

from ..errors import ErrorCode, TpError
from ..options import runtime
from ..output import err
from ..project_pull import pull_rows
from ..project_push import push_rows
from ..project_refresh import ProjectRefresh, refresh_projects
from ..project_sync import DEFAULT_TIMEOUT, ProjectSync, sync_projects
from ..registry import (
    ProjectEntry,
    check_name,
    load_registry,
    registry_path,
    stored_path,
    unknown_project,
    update_registry,
    with_base_env,
    with_project,
    without_project,
)
from ..registry_check import EntryState, entry_state, entry_states, registry_problems
from ..render.table import problem_table

projects_app = typer.Typer(
    no_args_is_help=True, help="The registry of projects tp can reach on this host."
)

NameArg = Annotated[str, typer.Argument(help="Project name, e.g. api.", show_default=False)]
PathArg = Annotated[Path, typer.Argument(help="The project's repository root.", show_default=False)]
EnvNameArg = Annotated[
    str,
    typer.Argument(help="Variable naming this host's root, e.g. SHARES_ROOT.", show_default=False),
]
GroupOption = Annotated[
    str | None, typer.Option("--group", help="Group, e.g. services.", show_default=False)
]
GroupsOption = Annotated[
    list[str] | None,
    typer.Option(
        "--group", help="Only these groups; repeat or comma-separate.", show_default=False
    ),
]
NamesArg = Annotated[
    list[str] | None,
    typer.Argument(
        help="Only these projects, e.g. api web; every one when none.", show_default=False
    ),
]
TimeoutOption = Annotated[
    float, typer.Option("--timeout", help="Seconds each git fetch may take before it fails.", min=1)
]
PullOption = Annotated[
    bool,
    typer.Option(
        "--pull", help="Also fast-forward each clean project that is only behind its upstream."
    ),
]
PushOption = Annotated[
    bool,
    typer.Option(
        "--push", help="Also push each project that is only ahead of its upstream; never forced."
    ),
]
PortableOption = Annotated[
    bool, typer.Option("--portable", help="Also report absolute paths, which hold on one host.")
]


def _state_json(state: EntryState) -> dict[str, Any]:
    """Return one entry's state as `tp projects list --json` reports it."""
    return {
        "name": state.name,
        "group": state.group,
        "path": state.path,
        "root": None if state.root is None else str(state.root),
        "available": state.available,
        "error": state.error,
    }


def _states_table(states: list[EntryState]) -> Table:
    """Return the entries as a table for a person."""
    table = Table(show_edge=False, pad_edge=False)
    for column in ("Name", "Group", "Root", "Store"):
        table.add_column(column, overflow="fold")
    for state in states:
        root = state.error if state.root is None else str(state.root)
        store = "yes" if state.available else ""
        table.add_row(state.name, state.group or "", root, store)
    return table


def _groups(given: list[str] | None) -> frozenset[str]:
    """Return the groups named by repeated or comma-separated `--group` values."""
    names: set[str] = set()
    for value in given or []:
        for part in value.split(","):
            if part.strip():
                names.add(part.strip())
    return frozenset(names)


@projects_app.command("list")
def projects_list_command(ctx: typer.Context, *, group: GroupsOption = None) -> None:
    """List every registered project, its root on this host, and whether it holds a store."""
    rt = runtime(ctx)
    file = registry_path()
    registry = load_registry(file)
    states = entry_states(registry, groups=_groups(group))
    data = {
        "registry": str(file),
        "base_env": registry.base_env,
        "projects": [_state_json(state) for state in states],
    }
    brief = "\n".join(state.name for state in states)
    rt.emitter.ok(data, _states_table(states), brief=brief)


def _registered(file: Path, name: str) -> dict[str, Any]:
    """Return what `add` reports: the registry file and the entry as now stored and resolved."""
    state = entry_state(name, load_registry(file), os.environ)
    return {"registry": str(file), "project": _state_json(state)}


def register_project(root: Path, name: str, group: str | None, file: Path) -> None:
    """Add or replace `name` in the registry at `file`, pointing at `root`.

    Args:
        root: The project's root directory.
        name: The name to register it under.
        group: The group to put it in, or `None` for none.
        file: The registry file.
    """
    check_name(name)
    if group is not None:
        check_name(group, "group")
    path = stored_path(root, load_registry(file))
    change = functools.partial(with_project, name=name, entry=ProjectEntry(path=path, group=group))
    update_registry(file, change)


@projects_app.command("add")
def projects_add_command(
    ctx: typer.Context, name: NameArg, path: PathArg, *, group: GroupOption = None
) -> None:
    """Register a project, or replace its entry; PATH is relative to the current directory."""
    rt = runtime(ctx)
    file = registry_path()
    root = path if path.is_absolute() else rt.cwd / path
    register_project(root, name, group, file)
    data = _registered(file, name)
    rt.emitter.ok(data, Text(f"{name} -> {data['project']['root']}"), brief=name)


@projects_app.command("rm")
def projects_rm_command(ctx: typer.Context, name: NameArg) -> None:
    """Remove a project from the registry; its store is not touched."""
    rt = runtime(ctx)
    file = registry_path()
    update_registry(file, functools.partial(without_project, name=name))
    rt.emitter.ok({"registry": str(file), "removed": name}, Text(f"removed {name}"), brief=name)


@projects_app.command("base")
def projects_base_command(ctx: typer.Context, env_name: EnvNameArg) -> None:
    """Set the variable that relative paths resolve against, e.g. SHARES_ROOT."""
    rt = runtime(ctx)
    file = registry_path()
    update_registry(file, functools.partial(with_base_env, base_env=env_name))
    data = {"registry": str(file), "base_env": env_name}
    rt.emitter.ok(data, Text(f"base_env = {env_name}"), brief=env_name)


@projects_app.command("check")
def projects_check_command(ctx: typer.Context, *, portable: PortableOption = False) -> None:
    """Report entries that are missing, hold no store, or share a root (exit 1 on problems)."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    file = registry_path()
    states = entry_states(load_registry(file))
    problems = registry_problems(states, portable=portable)
    if problems:
        if not rt.emitter.json_mode:
            err.print(problem_table(problems))
        raise TpError(
            ErrorCode.E_CHECK_FAILED,
            f"{len(problems)} problem(s) in the registry {file}",
            details={"registry": str(file), "problems": [vars(problem) for problem in problems]},
            hint="fix each entry with `tp projects add` or `tp projects rm`",
        )
    data = {"registry": str(file), "problems": [], "projects": len(states)}
    rt.emitter.ok(data, Text(f"ok: {len(states)} projects, no problems"))


def _refresh_table(outcomes: list[ProjectRefresh]) -> Table:
    """Return each project's refresh outcome as a table for a person."""
    table = Table(show_edge=False, pad_edge=False)
    for column in ("Name", "Outcome", "Files or reason", "Root"):
        table.add_column(column, overflow="fold")
    for outcome in outcomes:
        detail = "\n".join(outcome.changed) if outcome.changed else outcome.reason or ""
        table.add_row(outcome.name, outcome.outcome, detail, outcome.root or "")
    return table


@projects_app.command("refresh")
def projects_refresh_command(ctx: typer.Context, *, group: GroupsOption = None) -> None:
    """Run tp init --claude --refresh in every registered project; commit nothing (exit 1 if one fails)."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    file = registry_path()
    states = entry_states(load_registry(file), groups=_groups(group))
    outcomes = refresh_projects(states)
    projects = [dataclasses.asdict(outcome) for outcome in outcomes]
    failed = [outcome.name for outcome in outcomes if outcome.outcome == "failed"]
    if failed:
        if not rt.emitter.json_mode:
            err.print(_refresh_table(outcomes))
        raise TpError(
            ErrorCode.E_CHECK_FAILED,
            f"refresh failed in {len(failed)} project(s): {', '.join(failed)}",
            details={"registry": str(file), "failed": failed, "projects": projects},
            hint="fix each failed project's reason, then run tp projects refresh again",
        )
    data = {"registry": str(file), "projects": projects}
    changed = [outcome.name for outcome in outcomes if outcome.outcome == "changed"]
    rt.emitter.ok(data, _refresh_table(outcomes), brief="\n".join(changed))


def _count(value: int | None) -> str:
    """Return an ahead or behind count for the table, blank when unknown."""
    return "" if value is None else str(value)


def _with_reason(outcome: str | None, reason: str | None) -> str:
    """Return an outcome for the table, followed by its reason when it has one."""
    if outcome is None:
        return ""
    return outcome if reason is None else f"{outcome}: {reason}"


def _sync_table(outcomes: list[ProjectSync], *, pulled: bool, pushed: bool) -> Table:
    """Return each project's position after the fetch, and its pull and push if asked, as a table."""
    table = Table(show_edge=False, pad_edge=False)
    columns = ["Name", "Branch", "Upstream", "Ahead", "Behind", "Dirty", "Outcome"]
    if pulled:
        columns.append("Pull")
    if pushed:
        columns.append("Push")
    for column in columns:
        table.add_column(column, overflow="fold")
    for outcome in outcomes:
        cells = [
            outcome.name,
            outcome.branch or "",
            outcome.upstream or "",
            _count(outcome.ahead),
            _count(outcome.behind),
            "yes" if outcome.dirty else "",
            _with_reason(outcome.outcome, outcome.reason),
        ]
        if pulled:
            cells.append(_with_reason(outcome.pull, outcome.pull_reason))
        if pushed:
            cells.append(_with_reason(outcome.push, outcome.push_reason))
        table.add_row(*cells)
    return table


def _sync_failures(outcomes: list[ProjectSync]) -> list[str]:
    """Return the names of the projects whose fetch, fast-forward or push failed."""
    return [row.name for row in outcomes if "failed" in (row.outcome, row.pull, row.push)]


def _named_states(states: list[EntryState], names: list[str] | None) -> list[EntryState]:
    """Return the states named in `names`, in registry order; every state when none are named."""  # noqa: DOC501 - ruff reads `unknown_project(...)` as a class; raises TpError
    if not names:
        return states
    known = {state.name for state in states}
    for name in names:
        if name not in known:
            raise unknown_project(name)
    wanted = set(names)
    return [state for state in states if state.name in wanted]


@projects_app.command("sync")
def projects_sync_command(
    ctx: typer.Context,
    names: NamesArg = None,
    *,
    pull: PullOption = False,
    push: PushOption = False,
    timeout: TimeoutOption = DEFAULT_TIMEOUT,
) -> None:
    """Run git fetch in every registered project and report its branch against its upstream (exit 1 if a fetch fails).

    With --pull, also fast-forward each clean project that is only behind; a dirty or diverged
    one is skipped, and nothing is ever merged or rebased. With --push, also push each project
    that is only ahead; a behind or diverged one is skipped, and no push is ever forced.
    """  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    file = registry_path()
    states = _named_states(entry_states(load_registry(file)), names)
    outcomes = sync_projects(states, timeout=timeout)
    if pull:
        outcomes = pull_rows(outcomes)
    if push:
        outcomes = push_rows(outcomes, timeout=timeout)
    projects = [dataclasses.asdict(outcome) for outcome in outcomes]
    failed = _sync_failures(outcomes)
    if failed:
        if not rt.emitter.json_mode:
            err.print(_sync_table(outcomes, pulled=pull, pushed=push))
        raise TpError(
            ErrorCode.E_CHECK_FAILED,
            f"sync failed in {len(failed)} project(s): {', '.join(failed)}",
            details={"registry": str(file), "failed": failed, "projects": projects},
            hint="fix each failed project's reason, then run tp projects sync again",
        )
    data = {"registry": str(file), "projects": projects}
    behind = [outcome.name for outcome in outcomes if outcome.behind]
    rt.emitter.ok(data, _sync_table(outcomes, pulled=pull, pushed=push), brief="\n".join(behind))
