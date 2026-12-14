"""Help that lists a group's commands under section headings, in plain text (D-0001, Help sections).

`tp` keeps `rich_markup_mode=None`, so its help is click's plain text, which agents read; typer's
`rich_help_panel` would need rich markup. Instead `SectionedGroup.format_commands` writes one click
definition list per section: `visible_commands` lists the group's commands help shows (hidden
aliases left out), `sectioned` sorts them under the `SECTIONS` the subclass declares, in its
order, and any command no section names goes under `UNSECTIONED`, so it never vanishes from help.
A test asserts `unsectioned` is empty for every sectioned group, so a new command must be given a
section. `RootGroup` serves `tp`, `TaskGroup` serves `tp task`.
"""

from typing import ClassVar

# typer vendors click at `typer._click` and exports none of these types; an override of
# `format_commands` must name them, as aliases.py does for `invoke`.
from typer._click.core import Command, Context
from typer._click.formatting import HelpFormatter
from typer.core import TyperGroup

UNSECTIONED = "Other"
_SPACING = 6  # click's allowance beside the name column, as click's `format_commands` takes it

type Sections = tuple[tuple[str, tuple[str, ...]], ...]


def visible_commands(group: TyperGroup, ctx: Context) -> list[tuple[str, Command]]:
    """Return the commands of `group` that help lists, in registration order.

    Args:
        group: The group whose commands are listed.
        ctx: The context help is written in.

    Returns:
        Each command's name and the command, hidden ones left out.
    """
    commands: list[tuple[str, Command]] = []
    for name in group.list_commands(ctx):
        command = group.get_command(ctx, name)
        if command is None or command.hidden:
            continue
        commands.append((name, command))
    return commands


def sectioned(
    sections: Sections, commands: list[tuple[str, Command]]
) -> list[tuple[str, list[tuple[str, Command]]]]:
    """Return `commands` under the headings of `sections`, in its order; the rest under `Other`.

    Args:
        sections: Each heading and the names of the commands it lists, in help order.
        commands: The commands help lists.

    Returns:
        Each heading with its commands, headings with none left out.
    """
    by_name = dict(commands)
    placed: set[str] = set()
    laid: list[tuple[str, list[tuple[str, Command]]]] = []
    for heading, names in sections:
        under = [(name, by_name[name]) for name in names if name in by_name]
        placed.update(name for name, _ in under)
        if under:
            laid.append((heading, under))
    rest = [(name, command) for name, command in commands if name not in placed]
    if rest:
        laid.append((UNSECTIONED, rest))
    return laid


def unsectioned(group: SectionedGroup, ctx: Context) -> list[str]:
    """Return the names of the visible commands of `group` that no section lists.

    Args:
        group: The sectioned group.
        ctx: A context for the group.

    Returns:
        The names, in registration order; empty when every command has a heading.
    """
    named: set[str] = set()
    for _, names in group.SECTIONS:
        named.update(names)
    return [name for name, _ in visible_commands(group, ctx) if name not in named]


class SectionedGroup(TyperGroup):
    """A typer group whose help lists its commands under the headings of `SECTIONS`."""

    SECTIONS: ClassVar[Sections] = ()

    def format_commands(self, ctx: Context, formatter: HelpFormatter) -> None:
        """Write one definition list per section, each command's short help beside its name.

        Args:
            ctx: The context help is written in.
            formatter: Click's plain-text help formatter.
        """
        commands = visible_commands(self, ctx)
        if not commands:
            return
        limit = formatter.width - _SPACING - max(len(name) for name, _ in commands)
        for heading, under in sectioned(self.SECTIONS, commands):
            rows = [(name, command.get_short_help_str(limit)) for name, command in under]
            with formatter.section(heading):
                formatter.write_dl(rows)


class RootGroup(SectionedGroup):
    """`tp` itself: its 13 entries under Work, Views, Plan and Setup."""

    SECTIONS: ClassVar[Sections] = (
        ("Work", ("task", "question")),
        ("Views", ("status", "tree", "mine", "ui")),
        ("Plan", ("plan", "doc", "run", "projects")),
        ("Setup", ("store", "hook", "init")),
    )


class TaskGroup(SectionedGroup):
    """`tp task`: the loop, managing tasks, and the owner's verbs."""

    SECTIONS: ClassVar[Sections] = (
        ("Loop", ("next", "start", "brief", "verify", "note", "trailer", "done", "block")),
        ("Manage", ("add", "edit", "show", "list", "changes", "open")),
        ("Owner", ("unblock", "cancel", "reopen", "attest", "approve")),
    )
