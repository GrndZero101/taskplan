"""Talking to tmux about a pane `tp ui` opened: whether it is still there, and pasting into it.

The flow: `pane_alive` asks tmux to name the pane (`display-message`), and `paste_into` loads the
text into a tmux buffer of tp's own (`load-buffer`, the text on stdin, never on a command line),
then pastes it into the pane as a bracketed paste (`paste-buffer -p`) and deletes the buffer. A
shell that understands bracketed paste holds pasted lines for editing until Enter, so nothing
pasted runs by itself. Each step goes through `run_tmux`, injected so tests run no tmux.
"""

import subprocess
from collections.abc import Callable

BUFFER = "tp-send"  # the tmux buffer a paste goes through; deleted as it is pasted
TMUX_SECONDS = 10  # each call returns at once; past this, tmux is stuck

type TmuxRunner = Callable[[list[str], str], int]


def run_tmux(argv: list[str], stdin: str) -> int:
    """Run tmux command `argv` with `stdin` as its input, quietly, and return its exit code.

    Args:
        argv: The tmux command, `tmux` first.
        stdin: The text to give it on standard input; empty for none.

    Returns:
        The exit code; 127 when tmux cannot be started at all.
    """
    try:
        done = subprocess.run(  # noqa: S603 - a fixed tmux argv; the text goes on stdin
            argv,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=TMUX_SECONDS,
        )
    except OSError, subprocess.TimeoutExpired:
        return 127
    return done.returncode


def pane_alive(pane: str, runner: TmuxRunner = run_tmux) -> bool:
    """Return whether tmux still has pane `pane`.

    Args:
        pane: The pane's id, as `split-window -P` printed it, such as `%7`.
        runner: Runs a tmux command; replaced in tests.

    Returns:
        True when tmux can name the pane.
    """
    return runner(["tmux", "display-message", "-p", "-t", pane, "#{pane_id}"], "") == 0


def paste_into(pane: str, text: str, runner: TmuxRunner = run_tmux) -> bool:
    """Paste `text` into pane `pane` as a bracketed paste, without pressing Enter.

    Args:
        pane: The pane's id.
        text: The text to paste, as written.
        runner: Runs a tmux command; replaced in tests.

    Returns:
        True when both tmux steps succeeded.
    """
    if runner(["tmux", "load-buffer", "-b", BUFFER, "-"], text) != 0:
        return False
    return runner(["tmux", "paste-buffer", "-p", "-d", "-b", BUFFER, "-t", pane], "") == 0
