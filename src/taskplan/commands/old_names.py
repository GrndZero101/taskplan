"""`tp store old-names`: the old top-level command names left in a project's own files.

The old-to-new map comes from the aliases registered on the root group (`aliases.moves`); the
scan is `old_names.find_old_names`. The SessionStart hook counts the same hits (`old_names_note`).
"""

import dataclasses

import typer
from typer.core import TyperGroup

from ..aliases import moves
from ..old_names import OldName, find_old_names
from ..options import runtime
from ..store import Store


def project_old_names(ctx: typer.Context, store: Store, instructions_file: str) -> list[OldName]:
    """Return the old command names in `store`'s project, mapped by the aliases under `ctx`'s root.

    Args:
        ctx: Any context of the running command; its root holds the aliases.
        store: The project's store, whose root and tasks are read.
        instructions_file: The instructions file the project configures.

    Returns:
        Every hit, as `find_old_names` orders them.

    Raises:
        TypeError: The root command is not a group, so it holds no aliases.
    """
    root = ctx.find_root().command
    if not isinstance(root, TyperGroup):
        message = f"tp's root command is a {type(root).__name__}, not a group; run it as tp"
        raise TypeError(message)
    return find_old_names(
        store.paths.root, store.load_tasks(), moves(root), instructions_file=instructions_file
    )


def old_names_note(hits: list[OldName]) -> str:
    """Return the session brief's line about old command names, or "" when there are none.

    Args:
        hits: The old names found.

    Returns:
        The note, starting and ending with a newline, or an empty string.
    """
    if not hits:
        return ""
    count = len(hits)
    noun = "name" if count == 1 else "names"
    return (
        f"\n{count} old tp command {noun} left in this project's files. "
        "Run `tp store old-names` to list them, with the form that replaces each.\n"
    )


def _text(hits: list[OldName]) -> str:
    """Return one `path:line: old -> new` line per hit, or a line saying there are none."""
    if not hits:
        return "No old command names in this project's files.\n"
    lines = [f"{hit.path}:{hit.line}: {hit.old} -> {hit.new}" for hit in hits]
    return "\n".join(lines) + "\n"


def old_names_command(ctx: typer.Context) -> None:
    """List each old command name left in this project's files, with the form that replaces it.

    Reads the instructions files (CLAUDE.md, AGENTS.md), .claude/ and scripts/, and the stored
    verify commands. tp's own marked block and deny rules are skipped.
    """
    rt = runtime(ctx)
    store = rt.store()
    hits = project_old_names(ctx, store, rt.settings.claude_instructions_file)
    data = [dataclasses.asdict(hit) for hit in hits]
    rt.emitter.text(data, _text(hits))
