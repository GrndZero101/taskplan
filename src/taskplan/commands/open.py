"""`tp task open`: launch a terminal, a browser or claude on a task, at its project's root.

The command builds an `actions.Open` request, asks `actions.plan_open` what would run, then with
`--print` reports it, and otherwise starts it (`launching.start`), or writes the link to stdout
when there is no browser to open it with.
"""

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from .. import actions
from ..errors import ErrorCode, TpError
from ..launching import Launch, Target, start
from ..options import runtime
from .args import TaskIdArg

TerminalOption = Annotated[
    bool,
    typer.Option(
        "--terminal",
        help="A shell at the project root: a pane beside this one in tmux, else a new window.",
    ),
]
BrowserOption = Annotated[bool, typer.Option("--browser", help="Open a link from the task.")]
ClaudeOption = Annotated[
    bool, typer.Option("--claude", help="claude at the project root, told to work on the task.")
]
LinkOption = Annotated[
    int, typer.Option("--link", min=1, help="Which link to open, counting from 1.")
]
DirOption = Annotated[
    Path | None,
    typer.Option(
        "--dir", help="Start the terminal or claude in this directory, not the project root."
    ),
]
PrintOption = Annotated[bool, typer.Option("--print", help="Show what would run; run nothing.")]


def _target(*, terminal: bool, browser: bool, claude: bool) -> Target:
    """Return the one target asked for, or refuse none or several.

    Args:
        terminal: Whether `--terminal` was given.
        browser: Whether `--browser` was given.
        claude: Whether `--claude` was given.

    Returns:
        The single chosen target.

    Raises:
        TpError: `E_USAGE` when none or more than one target is named.
    """
    chosen = [
        target
        for target, wanted in (
            (Target.terminal, terminal),
            (Target.browser, browser),
            (Target.claude, claude),
        )
        if wanted
    ]
    if len(chosen) != 1:
        raise TpError(
            ErrorCode.E_USAGE,
            "name exactly one of --terminal, --browser or --claude",
            hint="e.g. tp task open T-0001 --terminal",
        )
    return chosen[0]


def command_text(argv: list[str]) -> str:
    """Return `argv` as one line a person can read and paste on this platform.

    Args:
        argv: The command and its arguments.

    Returns:
        The quoted command line, in Windows or POSIX style.
    """
    if sys.platform == "win32":
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


def _launch_data(launch: Launch) -> dict[str, object]:
    """Return a launch as the JSON `--print` writes."""
    return {"argv": launch.argv, "inline": launch.inline, "url": launch.url}


def open_command(  # noqa: PLR0913
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    terminal: TerminalOption = False,
    browser: BrowserOption = False,
    claude: ClaudeOption = False,
    link: LinkOption = 1,
    directory: DirOption = None,
    print_only: PrintOption = False,
) -> None:
    """Launch a terminal, a browser or claude on a task; nothing from the task's text is run."""
    target = _target(terminal=terminal, browser=browser, claude=claude)
    rt = runtime(ctx)
    request = actions.Open(rt.settings.project, task_id, target, link=link, directory=directory)
    launch = actions.plan_open(rt, request)
    shown = command_text(launch.argv) if launch.argv else (launch.url or "")
    if print_only:
        rt.emitter.ok(_launch_data(launch), Text(shown), brief=shown)
        return
    if not launch.argv and not launch.use_webbrowser:
        rt.emitter.ok(_launch_data(launch), Text(shown), brief=shown)
        return
    pane = start(launch, actions.open_directory(rt, request))
    data = {**_launch_data(launch), "pane": pane}
    rt.emitter.ok(data, Text(f"started: {shown}"), brief=shown)
