"""`tp ui`: every registered project, and the owner's queue across them, as a full-screen app.

The command refuses without the `tui` extra (`textual_missing`) and refuses `--root`, loads every
project in the asked groups (`tui.data.load_snapshot`), and picks the tab to open on
(`tui.start.chosen_start`: `--start`, else `--project NAME`, else the registry's `[ui] start`,
by default the project the working directory is in; `tui.start.start_steps` turns it into the
app's opening steps, and `tui.start.start_note` says why it is not the project asked for). It
hands them to `run_screen`, which imports the Textual app only now so no other command pays for it.
"""

import importlib.util
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from typing import Annotated, Any, Protocol

import typer
from loguru import logger

from ..errors import ErrorCode, TpError
from ..logging_setup import configure_logging
from ..options import runtime
from ..registry import Registry, StartTab, load_registry, registry_path
from ..tui.data import Snapshot, load_snapshot
from ..tui.history import Step
from ..tui.start import PROJECTS, chosen_start, start_note, start_steps
from ..waits import WaitReader
from .board import GroupsOption, board_groups

INSTALL_HINT = "install the extra: uv tool install 'taskplan[tui]' (or pip install 'taskplan[tui]')"


def textual_missing(find: Callable[[str], Any] = importlib.util.find_spec) -> TpError | None:
    """Return the refusal when Textual is not installed, else None.

    Args:
        find: Looks up a module spec by name; replaced in tests.

    Returns:
        An `E_USAGE` error naming the install hint, or `None` when Textual is there.
    """
    if find("textual") is not None:
        return None
    return TpError(
        ErrorCode.E_USAGE, "tp ui needs Textual, which is not installed", hint=INSTALL_HINT
    )


class _LineSink(Protocol):
    """Anything with a `log_line(message)`: the app, while it owns the screen."""

    def log_line(self, message: str) -> None:
        """Take one formatted log line."""


@contextmanager
def screen_logging(app: _LineSink) -> Generator[None]:
    """Send log lines to `app` instead of stderr while the app owns the screen, then restore it.

    loguru's sink holds the real stderr, which Textual cannot redirect, so a warning from a store
    write would otherwise draw over the screen.

    Args:
        app: Takes each formatted log line.

    Yields:
        Nothing; the logging swap holds while the caller's block runs.
    """
    logger.remove()
    sink = logger.add(app.log_line, level="DEBUG", format="{level} {name}: {message}")
    try:
        yield
    finally:
        logger.remove(sink)
        configure_logging()


def run_screen(
    snapshot: Snapshot,
    registry: Registry,
    start: Sequence[Step] = PROJECTS,
    note: str | None = None,
) -> None:
    """Run the app over `snapshot` until the owner quits.

    Args:
        snapshot: The loaded queue and unreadable projects.
        registry: The project registry, for the app's own lookups.
        start: The steps the app opens with, oldest first; it shows the last.
        note: Why the app opens on Projects rather than the project asked for, or None.
    """
    from ..tui.app import TpApp  # noqa: PLC0415 - Textual is an optional extra, loaded only here
    from ..tui.clipboard import (  # noqa: PLC0415 - beside the app, which is all that uses it
        clipboard_command,
        system_copier,
    )

    copier = system_copier(clipboard_command())
    app = TpApp(snapshot, registry, start=start, note=note, copier=copier)
    with screen_logging(app):
        app.run()


StartOption = Annotated[
    StartTab | None,
    typer.Option(
        "--start",
        help="The tab to open on: here (the project you are in), projects or mine. "
        "Overrides start under [ui] in the registry file.",
        show_default=False,
    ),
]


def ui_command(
    ctx: typer.Context, *, group: GroupsOption = None, start: StartOption = None
) -> None:
    """Open every registered project, on the one you are in, with your queue one key away (m).

    Inside a registered project, or with --project NAME, it opens on that project, with the list of
    every project one key away (Escape). Set `start = "projects"` or `"mine"` under `[ui]` in the
    registry file, or pass --start, to open on that tab instead.
    """  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    groups = board_groups(group)
    if rt.settings.root is not None:
        raise TpError(
            ErrorCode.E_USAGE,
            "tp ui reads every registered project, so takes no --root",
            hint="drop --root and TP_ROOT; tp ui --project NAME opens on that project",
        )
    missing = textual_missing()
    if missing is not None:
        raise missing
    registry = load_registry(registry_path())
    choice = chosen_start(start, rt.settings.project, registry, rt.cwd)
    snapshot = load_snapshot(groups, registry, WaitReader())
    note = start_note(snapshot, registry, choice)
    run_screen(snapshot, registry, start_steps(snapshot, choice), note)
