"""`tp hook session-start` and `tp hook stop`: the Claude Code hook entry points.

Both always print plain text, never the JSON envelope, even with `TP_JSON=1`: Claude Code reads a
hook's stdout (SessionStart) or stderr and exit code (Stop) directly. Neither ever fails the
session: without a store, or on an unreadable one, each logs a warning and exits 0.
"""

import json
import sys
from collections.abc import Mapping
from typing import Any

import typer
from loguru import logger

from ..claude_setup import integration_is_stale
from ..errors import TpError
from ..hooks import (
    StopContext,
    merge_driver_note,
    read_hook_state,
    session_brief,
    stop_decision,
    write_hook_state,
)
from ..merge_install import missing_drivers
from ..models import Task
from ..options import Runtime, runtime
from ..parents import unreconciled
from ..scope import scope_events
from ..store import Store
from ..waits import WaitReader, describe_waiting, unsatisfied
from .old_names import old_names_note, project_old_names

hook_app = typer.Typer(no_args_is_help=True, help="Claude Code hook entry points.")

BLOCK_EXIT_CODE = 2
STALE_SKILL_NOTE = (
    "\nThe taskplan skill, or tp's instructions block, differs from the "
    "installed tp's. Run `tp init --claude --refresh` to update them, then reread the skill.\n"
)


def _open_store(rt: Runtime) -> Store | None:
    """Return the store, or None (logged) when there is none."""
    try:
        return rt.store()
    except TpError as exc:
        logger.info("no tp store, hook does nothing: {}", exc.message)
        return None


def _orphan_ids(rt: Runtime, tasks: Mapping[str, Task]) -> list[str]:
    """Return the open items without a milestone, but only when the mode is `all`."""
    return unreconciled(tasks, rt.settings.require_parent)


def _parse_payload(text: str) -> dict[str, Any]:
    """Return the hook's JSON input, or an empty mapping when there is none or it is invalid."""
    if not text.strip():
        return {}
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("ignoring hook input that is not JSON: {}", exc)
        return {}
    return payload if isinstance(payload, dict) else {}


def _old_names_line(ctx: typer.Context, store: Store, instructions_file: str) -> str:
    """Return the brief's line counting old command names, "" (logged) when the files cannot be read."""
    try:
        hits = project_old_names(ctx, store, instructions_file)
    except OSError as exc:
        logger.warning("cannot look for old command names: {}", exc)
        return ""
    return old_names_note(hits)


@hook_app.command("session-start")
def session_start_command(ctx: typer.Context) -> None:
    """Print a compact brief of the plan for Claude's context (at most 2,000 characters)."""
    rt = runtime(ctx)
    store = _open_store(rt)
    if store is None:
        return
    try:
        tasks = {task.id: task for task in store.load_tasks()}
    except TpError as exc:
        logger.warning("cannot read the tp store: {}", exc.message)
        return
    events = scope_events(tasks, store.load_events)
    waiting = describe_waiting(unsatisfied(tasks.values(), WaitReader()))
    sys.stdout.write(
        session_brief(tasks, waiting=waiting, events=events, orphans=_orphan_ids(rt, tasks))
    )
    sys.stdout.write(merge_driver_note(missing_drivers(store.paths.root)))
    settings = rt.settings
    if integration_is_stale(
        store.paths.root, settings.claude_instructions_file, settings.claude_skill_scope
    ):
        sys.stdout.write(STALE_SKILL_NOTE)
    sys.stdout.write(_old_names_line(ctx, store, settings.claude_instructions_file))


@hook_app.command("stop")
def stop_command(ctx: typer.Context) -> None:
    """Block Claude from stopping while ready or doing tasks remain (exit 2), within limits."""  # noqa: DOC501 - a command's docstring is its --help
    payload = _parse_payload(sys.stdin.read() if not sys.stdin.isatty() else "")
    rt = runtime(ctx)
    store = _open_store(rt)
    if store is None:
        return
    try:
        tasks = {task.id: task for task in store.load_tasks()}
    except TpError as exc:
        logger.warning("cannot read the tp store, allowing the stop: {}", exc.message)
        return
    state = read_hook_state(store.paths.hookstate)
    held = frozenset(unsatisfied(tasks.values(), WaitReader()))
    decision = stop_decision(
        tasks,
        context=StopContext(held=held, orphans=tuple(_orphan_ids(rt, tasks))),
        stop_hook_active=bool(payload.get("stop_hook_active")),
        state=state,
        max_blocks=rt.settings.max_stop_blocks,
    )
    write_hook_state(store.paths.hookstate, decision.state)
    if decision.allow:
        logger.info("allowing stop: {}", decision.message)
        if decision.waits_for_a_person():
            message = {"systemMessage": f"tp: {decision.message}"}
            sys.stdout.write(json.dumps(message) + "\n")
        return
    typer.echo(decision.message, err=True)
    raise typer.Exit(BLOCK_EXIT_CODE)
