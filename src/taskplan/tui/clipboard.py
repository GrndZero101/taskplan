"""Copy to the system clipboard through the platform's own tool, beside the terminal's OSC 52.

Textual copies by writing OSC 52 to the terminal, which a multiplexer can drop (tmux does, with
`set-clipboard external`) and macOS Terminal ignores. So `tp ui` also hands the text to a
clipboard command: `clipboard_command` picks one for the platform from what is installed, once at
start-up, and `system_copier` wraps it in the function `NavApp.copy_to_clipboard` calls after
sending OSC 52; that function runs it through `copy_with`. Windows has no command here: Windows
Terminal honours OSC 52, and no multiplexer sits in between.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import partial

from loguru import logger

COPY_TIMEOUT_SECONDS = 2.0
Which = Callable[[str], str | None]
Run = Callable[..., object]


def _linux_command(environ: Mapping[str, str], which: Which) -> list[str] | None:
    """Return the clipboard command for the display the session runs on, if one is installed."""
    wl_copy = which("wl-copy") if environ.get("WAYLAND_DISPLAY") else None
    if wl_copy is not None:
        return [wl_copy]
    if not environ.get("DISPLAY"):
        return None
    xclip = which("xclip")
    if xclip is not None:
        return [xclip, "-selection", "clipboard"]
    xsel = which("xsel")
    return [xsel, "--clipboard", "--input"] if xsel is not None else None


def clipboard_command(
    platform: str = sys.platform,
    environ: Mapping[str, str] = os.environ,
    which: Which = shutil.which,
) -> list[str] | None:
    """Return the command that copies its standard input to the system clipboard, or None.

    Args:
        platform: The `sys.platform` to choose for.
        environ: The environment, which names the display a Linux session runs on.
        which: Finds an installed program's path, or None.

    Returns:
        `pbcopy` on macOS; on Linux `wl-copy` under Wayland, else `xclip` or `xsel` under X;
        None on Windows, or when no such command is installed.
    """
    if platform == "darwin":
        pbcopy = which("pbcopy")
        return [pbcopy] if pbcopy is not None else None
    if platform == "win32":
        return None
    return _linux_command(environ, which)


def copy_with(command: Sequence[str], text: str, run: Run = subprocess.run) -> None:
    """Pipe `text` to `command`; log a failure instead of raising, since OSC 52 went out too.

    Args:
        command: The clipboard command, from `clipboard_command`.
        text: The text to copy.
        run: Runs the command; replaced in tests.
    """
    try:
        run(
            list(command),
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=COPY_TIMEOUT_SECONDS,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.exception("cannot copy with {}: {}", command[0], error)


def system_copier(command: Sequence[str] | None) -> Callable[[str], None] | None:
    """Return a function that copies text with `command`, or None when there is no command.

    Args:
        command: The clipboard command, from `clipboard_command`, or None.

    Returns:
        `copy_with` bound to `command`, or None.
    """
    if command is None:
        return None
    return partial(copy_with, list(command))
