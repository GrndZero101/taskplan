"""Running a task's verify command and capturing the result.

`run_verify` runs `<shell> -c <command>` (bash by default; `verify_shell` in config) from the
repo root with `TP_TASK_ID` set. Output goes to a temp file rather than a pipe, so a background
grandchild that keeps the pipe open cannot hang the wait. On timeout the whole process tree is
killed (`_kill_tree`): a process group on POSIX, `taskkill /T` on Windows. The last
`OUTPUT_TAIL_CHARS` characters of combined stdout and stderr are kept, whatever the outcome.
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import IO

from loguru import logger

from .errors import ErrorCode, TpError
from .models import VerifyResult, utc_now

OUTPUT_TAIL_CHARS = 4000
TIMEOUT_EXIT_CODE = 124  # what GNU `timeout` returns, so a timeout reads the same in both
KILL_GRACE_S = 5.0


def resolve_shell(shell: str, which: Callable[[str], str | None] = shutil.which) -> str:
    """Return the full path of `shell`, or raise naming the setting that chooses it.

    Args:
        shell: The shell's name or path.
        which: The lookup for an executable on `PATH`.

    Returns:
        The full path of the shell.

    Raises:
        TpError: `E_VALIDATION` when `shell` is not on `PATH`.
    """
    found = which(shell)
    if found is not None:
        return found
    raise TpError(
        ErrorCode.E_VALIDATION,
        f"cannot find the verify shell {shell!r} on PATH",
        details={"shell": shell},
        hint="install it, or set verify_shell in .plan/config.toml (or TP_VERIFY_SHELL)",
    )


def tail(text: str, limit: int = OUTPUT_TAIL_CHARS) -> str:
    """Return the last `limit` characters of `text`.

    Args:
        text: The text to cut.
        limit: How many characters to keep.

    Returns:
        `text`, or its last `limit` characters when it is longer.
    """
    return text[-limit:] if len(text) > limit else text


def _creation_flags() -> int:
    """Return the Windows flag that gives the command its own process group; 0 elsewhere."""
    if sys.platform == "win32":
        return subprocess.CREATE_NEW_PROCESS_GROUP
    return 0


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Kill `process` and everything it started."""
    if sys.platform == "win32":
        taskkill = shutil.which("taskkill") or "taskkill"
        subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [taskkill, "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            logger.debug("process group {} already gone", process.pid)
    process.kill()


def _wait(process: subprocess.Popen[bytes], timeout: float) -> bool:
    """Return True when `process` timed out: wait for it, and on timeout kill its tree."""
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        logger.warning("verify command timed out after {}s; killing it", timeout)
        _kill_tree(process)
        process.wait(timeout=KILL_GRACE_S)
        return True
    return False


def _read_output(handle: IO[bytes]) -> str:
    """Return everything written to the capture file, decoded leniently."""
    handle.seek(0)
    return handle.read().decode("utf-8", errors="replace")


def run_verify(  # noqa: PLR0913 - each input is independent and injectable for tests
    command: str,
    *,
    cwd: Path,
    timeout: float,
    env: Mapping[str, str],
    shell: str = "bash",
    now: Callable[[], datetime] = utc_now,
    clock: Callable[[], float] = time.monotonic,
) -> VerifyResult:
    """Run `command` with `shell -c` in `cwd` and return what happened. Never raises on failure.

    Args:
        command: The verify command line.
        cwd: The directory to run it in.
        timeout: How many seconds to allow before the process tree is killed.
        env: The environment to run it with.
        shell: The shell that runs `command`.
        now: The clock that stamps the result.
        clock: The monotonic clock that measures the duration.

    Returns:
        The exit code, duration and output tail; exit code 124 when it timed out.
    """
    argv = [resolve_shell(shell), "-c", command]
    logger.debug("running verify {!r} in {}", argv, cwd)
    stamp = now()
    started = clock()
    with tempfile.TemporaryFile() as capture:
        process = subprocess.Popen(  # noqa: S603 - argument list, the shell is chosen by config
            argv,
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=capture,
            stderr=subprocess.STDOUT,
            creationflags=_creation_flags(),
            start_new_session=sys.platform != "win32",
        )
        timed_out = _wait(process, timeout)
        output = _read_output(capture)
    duration = round(clock() - started, 3)
    exit_code = TIMEOUT_EXIT_CODE if timed_out else process.returncode
    if timed_out:
        output += f"\n[tp] verify timed out after {timeout:g}s and was killed\n"
    return VerifyResult(
        ts=stamp,
        exit_code=exit_code,
        duration_s=duration,
        output_tail=tail(output),
        timed_out=timed_out,
    )


def verify_env(task_id: str, base: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Return the environment for a verify run: `base` plus `TP_TASK_ID`.

    Args:
        task_id: The id of the task being verified.
        base: The environment to start from.

    Returns:
        A copy of `base` with `TP_TASK_ID` set.
    """
    env = dict(base)
    env["TP_TASK_ID"] = task_id
    return env
