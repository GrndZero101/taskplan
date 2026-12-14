"""Old top-level command names, kept as hidden aliases of the grouped forms that replace them.

A command that moves into a group is registered twice in `cli.py`: under its group, and, through
`alias`, under its old top-level name, hidden from help, as an `AliasCommand`. A whole group that
moves under another (`tp export` to `tp store export`) is registered the same way through
`alias_group`, as an `AliasGroup`. Both forms run the same functions, so stdout and the exit code
are the same; the alias first logs one warning naming the new form (`_announce`).

The map from old name to new is never written down a second time: `moves` reads it from the command
tree typer builds, matching each alias to the grouped command with the same key (`_key`: the
function a command runs, or the set of them a group's commands run), found by `_grouped`. An alias
looks up its own new form the same way, and so does anything else that needs the map, such as
`tp store old-names` and the test that keeps old names out of tp's own text.
"""

import dataclasses
import inspect
from collections.abc import Callable
from typing import Any, override

import typer
from loguru import logger

# typer vendors click at `typer._click` and exports neither type; an override of `invoke` must
# name them. typer_entrypoint.py imports the vendored exceptions the same way.
from typer._click.core import Command, Context
from typer.core import TyperCommand, TyperGroup

from .config import PROG_NAME

type CommandFunction = Callable[..., Any]
type Key = CommandFunction | frozenset[CommandFunction]


@dataclasses.dataclass(frozen=True)
class Move:
    """A command that moved into a group: its old top-level name and its new form."""

    old: str
    new: str


def _function(command: Command) -> CommandFunction | None:
    """Return the function a command runs, under the wrapper typer puts around it."""
    if command.callback is None:
        return None
    return inspect.unwrap(command.callback)


def _key(command: Command) -> Key | None:
    """Return a command's function, or for a group the set its commands run: same key, same command."""
    if not isinstance(command, TyperGroup):
        return _function(command)
    functions: set[CommandFunction] = set()
    for sub in command.commands.values():
        function = _function(sub)
        if function is not None:
            functions.add(function)
    return frozenset(functions) or None


def _grouped(root: TyperGroup) -> dict[Key, str]:
    """Return the key of each command in a visible group, beside its form: `question ask`."""
    found: dict[Key, str] = {}
    for group_name, group in root.commands.items():
        if not isinstance(group, TyperGroup) or group.hidden:
            continue
        for name, command in group.commands.items():
            key = _key(command)
            if key is not None:
                found.setdefault(key, f"{group_name} {name}")
    return found


def _new_form(root: Command, alias_command: Command) -> str | None:
    """Return the grouped form that replaces `alias_command` under `root`, if there is one."""
    key = _key(alias_command)
    if not isinstance(root, TyperGroup) or key is None:
        return None
    return _grouped(root).get(key)


def moves(root: TyperGroup) -> list[Move]:
    """Return every alias under `root`, beside the grouped form that replaces it.

    Args:
        root: The group typer builds from the app, e.g. `typer.main.get_group(app)`.

    Returns:
        One `Move` per alias, command or group, in registration order.

    Raises:
        ValueError: An alias runs what no grouped command runs.
    """
    found: list[Move] = []
    for name, command in root.commands.items():
        if not isinstance(command, AliasCommand | AliasGroup):
            continue
        new = _new_form(root, command)
        if new is None:
            message = f"alias {name} runs no grouped command; register its grouped form first"
            raise ValueError(message)
        found.append(Move(name, new))
    return found


def _announce(command: Command, ctx: Context) -> None:
    """Log one warning naming the form that replaces the alias `ctx` runs."""
    new = _new_form(ctx.find_root().command, command)
    if new is None:
        return
    logger.warning(
        "{prog} {old} is now {prog} {new}; the old name still works, for now",
        prog=PROG_NAME,
        old=ctx.info_name,
        new=new,
    )


class AliasCommand(TyperCommand):
    """An old top-level name: logs the form that replaces it, then runs the same command."""

    @override
    def invoke(self, ctx: Context) -> Any:
        """Log one warning naming the new form, then run the command as its new form would.

        Args:
            ctx: The command's context; its root holds the grouped form.

        Returns:
            What the command returns.
        """
        _announce(self, ctx)
        return super().invoke(ctx)


class AliasGroup(TyperGroup):
    """An old top-level group: logs the form that replaces it, then runs the same command."""

    @override
    def invoke(self, ctx: Context) -> Any:
        """Log one warning naming the new form, then run the subcommand as the new form would.

        Args:
            ctx: The group's context; its root holds the grouped form.

        Returns:
            What the subcommand returns.
        """
        _announce(self, ctx)
        return super().invoke(ctx)


def alias(app: typer.Typer, old: str) -> Callable[[CommandFunction], CommandFunction]:
    """Return the decorator that registers a command under its old name, hidden, as an alias.

    Args:
        app: The app the old name is registered on, `tp`'s root.
        old: The old top-level name, e.g. `ask`.

    Returns:
        The decorator: `alias(app, "ask")(ask_command)`.
    """
    return app.command(old, cls=AliasCommand, hidden=True)


def alias_group(app: typer.Typer, group: typer.Typer, old: str) -> None:
    """Register `group` on `app` under its old name too, hidden, as an alias.

    Args:
        app: The app the old name is registered on, `tp`'s root.
        group: The group that moved, already registered under its new parent.
        old: The old top-level name, e.g. `export`.
    """
    app.add_typer(group, name=old, cls=AliasGroup, hidden=True)
