"""The terminal check on what only a person should do to a checkpoint.

`tp task approve` closes a checkpoint; `tp task reopen` and `tp task cancel` of one, and `tp task edit --rm-dep` of an
open one, undo or sidestep it. Each refuses with `E_USAGE` unless stdin is a terminal, which an
agent's tool shell does not have. `approve_requires_tty = false` turns the check off, for tests and
for projects that want no such guard.

This is a guardrail, not authentication: it stops an agent drifting past a checkpoint, not one
determined to run a shell with a terminal. Commands call `at_terminal` once and pass the answer
down, so the rules themselves (`lifecycle`, `editing`) stay free of I/O.

On Windows `isatty()` is true for any character device, including `NUL`, which is what an agent's
tool shell usually hands a command as stdin. There, stdin must also be a real console
(`_is_console`: `GetConsoleMode` succeeds on its handle). A terminal that is not a Windows console,
such as Git Bash's mintty without `winpty`, therefore does not count either.
"""

import sys
from typing import TextIO

if sys.platform == "win32":
    import ctypes
    import msvcrt

    def _is_console(fd: int) -> bool:
        """Return True when `fd` is a Windows console, which `NUL` and pipes are not."""
        handle = msvcrt.get_osfhandle(fd)
        mode = ctypes.c_uint32()
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))

else:

    def _is_console(fd: int) -> bool:
        """Return True: on POSIX, `isatty()` alone already tells a terminal from `/dev/null`."""
        del fd
        return True


from .errors import ErrorCode, TpError

TERMINAL_HINT = "run it yourself in a terminal; an agent's tool shell has none"


def stdin_is_terminal(stdin: TextIO | None = None) -> bool:
    """Return True when `stdin` (default: the process's) is an interactive terminal.

    Args:
        stdin: The stream to test; the process's `sys.stdin` when None.

    Returns:
        True when the stream is a terminal.
    """
    stream = sys.stdin if stdin is None else stdin
    if stream is None or not stream.isatty():
        return False
    return _is_console(stream.fileno())


def at_terminal(*, required: bool, stdin: TextIO | None = None) -> bool:
    """Return True when a person-only action may go ahead: the check is off, or stdin is a tty.

    Args:
        required: Whether the action needs a person at a terminal.
        stdin: The stream to test; the process's `sys.stdin` when None.

    Returns:
        True when the action may proceed.
    """
    return not required or stdin_is_terminal(stdin)


def needs_terminal(action: str, task_id: str) -> TpError:
    """Return the `E_USAGE` error for a person-only `action` attempted without a terminal.

    Args:
        action: What was attempted, phrased to precede the task id.
        task_id: The task it was attempted on.

    Returns:
        The `TpError` to raise.
    """
    return TpError(
        ErrorCode.E_USAGE,
        f"{action} {task_id} must be done by a person at a terminal, and stdin is not one",
        details={"id": task_id, "action": action},
        hint=TERMINAL_HINT,
    )
