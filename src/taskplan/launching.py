"""Deciding and starting a launch on a task: a terminal, a browser, or claude, at the project root.

The flow: `task_links` finds the http(s) links in a task's description. `plan_launch` turns a
target into a `Launch` — the exec list to run and whether it runs inline — choosing, for a
terminal or claude, the host registry's launcher, else a new tmux window, else inline; for a
browser, the registry's browser, else Python's `webbrowser` when there is a display
(`has_display`), else no command at all, leaving the caller to show the URL. `start` runs a
`Launch`. Nothing here ever builds a shell string: only the project root, the task's id and a
link the owner picked reach a command line, each as one element.
"""

import re
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from .errors import ErrorCode, TpError
from .registry import Launch as LaunchTable

CWD_PLACEHOLDER = "{cwd}"
CAPTURE_SECONDS = 10  # a tmux split returns at once; past this, it is stuck
PANE_FORMAT = "#{pane_id}"  # what `tmux split-window -P -F` prints: the new pane's id, `%12`
_MARKDOWN_LINK = re.compile(r"\]\(([^)\s]+)\)")
_BARE_URL = re.compile(r"https?://[^\s<>()\[\]`'\"]+")
_TRAILING = ".,;:!?"
# An absolute path, POSIX or Windows, not inside a URL: no word, `:`, `/` or `.` just before it.
_ABSOLUTE_PATH = re.compile(r"(?<![\w:/.\\])(?:[A-Za-z]:[\\/]|/)[^\s`'\"<>|*?,;()\[\]]+")
_SCHEMES = frozenset({"http", "https"})


class Target(StrEnum):
    """What to launch on a task."""

    terminal = "terminal"
    browser = "browser"
    claude = "claude"


@dataclass(frozen=True)
class Launch:
    """A decided launch: the argv to run (empty for none), and how.

    `inline` runs it in the foreground, in this terminal. `url` is the link for a browser launch;
    with `use_webbrowser` the caller opens it with Python's `webbrowser`, and with an empty `argv`
    and no `use_webbrowser` the caller shows or copies it instead. With `reports_pane` it is a tmux
    split that prints the new pane's id, which `start` returns.
    """

    argv: list[str]
    inline: bool
    url: str | None = None
    use_webbrowser: bool = field(default=False)
    reports_pane: bool = field(default=False)  # it prints the tmux pane it opened, to keep


def _is_web(url: str) -> bool:
    """Return True for an http or https URL with a host."""
    parts = urlsplit(url)
    return parts.scheme in _SCHEMES and bool(parts.netloc)


def task_links(description: str) -> list[str]:
    """Return the http(s) links in `description`: markdown targets and bare URLs, in order, once.

    Args:
        description: The task's description text.

    Returns:
        The distinct web links, in the order they appear.
    """
    marked = [(match.start(1), match.group(1)) for match in _MARKDOWN_LINK.finditer(description)]
    bare = [
        (match.start(), match.group().rstrip(_TRAILING))
        for match in _BARE_URL.finditer(description)
    ]
    found = sorted([*marked, *bare])
    links: list[str] = []
    for _, url in found:
        if _is_web(url) and url not in links:
            links.append(url)
    return links


def runbook_dirs(description: str, is_dir: Callable[[Path], bool] = Path.is_dir) -> list[Path]:
    """Return the absolute paths `description` names that are directories here, in order, once.

    A runbook that works in several folders names them; the shell can then open in one. Nothing
    is run: a path found here is only ever a working directory. `_ABSOLUTE_PATH` matches only
    rooted paths, so no `is_absolute` check follows it: on Windows a POSIX `/srv/app` has no
    drive and is not absolute, yet names that folder on the current drive, and `is_dir` decides.

    Args:
        description: The task's description text.
        is_dir: Whether a path is an existing directory; replaced in tests.

    Returns:
        The distinct existing directories, in the order they appear.
    """
    found: list[Path] = []
    for match in _ABSOLUTE_PATH.finditer(description):
        path = Path(match.group().rstrip(_TRAILING))
        if path not in found and is_dir(path):
            found.append(path)
    return found


def has_display(environ: Mapping[str, str], platform: str = sys.platform) -> bool:
    """Return True when a local browser can open: Windows, macOS, or X11/Wayland set.

    Args:
        environ: The environment to read.
        platform: The platform name; replaced in tests.

    Returns:
        Whether a display is available.
    """
    if platform in {"win32", "darwin"}:
        return True
    return bool(environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY"))


def claude_prompt(qualified: str, bare: str) -> str:
    """Return the prompt claude starts with: the task's id, and nothing from its text.

    Args:
        qualified: The task's id with its project, `project:T-0001`.
        bare: The task's id without the project.

    Returns:
        The prompt text.
    """
    return f"Work on {qualified}. Run `tp task show {bare}` first."


def shell_for(environ: Mapping[str, str], platform: str = sys.platform) -> str:
    """Return the user's shell: `%COMSPEC%` on Windows, `$SHELL` elsewhere.

    Args:
        environ: The environment to read.
        platform: The platform name; replaced in tests.

    Returns:
        The shell's command, `cmd.exe` or `sh` when the variable is unset.
    """
    if platform == "win32":
        return environ.get("COMSPEC") or "cmd.exe"
    return environ.get("SHELL") or "sh"


class LaunchError(TpError):
    """A launched program could not be started: not installed, or not runnable."""

    def __init__(self, program: str, cause: OSError | subprocess.TimeoutExpired) -> None:
        """Name `program` and why it could not start."""
        super().__init__(
            ErrorCode.E_USAGE,
            f"cannot start {program}: {cause}",
            details={"program": program},
            hint="install it, or set another command in the registry's [launch] table",
        )


def _substituted(launcher: list[str], root: Path) -> list[str]:
    """Return `launcher` with each element that is exactly `{cwd}` replaced by `root`."""
    return [str(root) if part == CWD_PLACEHOLDER else part for part in launcher]


def _in_terminal(
    program: list[str],
    root: Path,
    launch: LaunchTable | None,
    environ: Mapping[str, str],
    *,
    beside: bool,
) -> Launch:
    """Return `program` run in the launcher, else in tmux, else inline.

    In tmux, `beside` splits a pane off the current one, printing its id; otherwise a new window.
    """
    if launch is not None and launch.terminal is not None:
        return Launch([*_substituted(launch.terminal, root), *program], inline=False)
    if "TMUX" not in environ:
        return Launch(program, inline=True)
    if beside:
        split = ["tmux", "split-window", "-h", "-P", "-F", PANE_FORMAT, "-c", str(root)]
        return Launch([*split, *program], inline=False, reports_pane=True)
    return Launch(["tmux", "new-window", "-c", str(root), *program], inline=False)


def _pick_link(links: list[str], link: int) -> str:
    """Return link number `link` (from 1), or refuse naming how many there are.

    Args:
        links: The task's web links.
        link: Which one to take, from 1.

    Returns:
        The chosen link.

    Raises:
        TpError: `E_USAGE` when there are no links or `link` is out of range.
    """
    if not links:
        raise TpError(
            ErrorCode.E_USAGE,
            "the task has no http(s) link to open",
            hint="add one to its description with tp task edit --desc",
        )
    if not 1 <= link <= len(links):
        raise TpError(
            ErrorCode.E_USAGE,
            f"the task has {len(links)} link(s); --link {link} is out of range",
            details={"links": links},
            hint=f"pass --link 1 to --link {len(links)}",
        )
    return links[link - 1]


def _in_browser(url: str, launch: LaunchTable | None, *, display: bool) -> Launch:
    """Return the browser launch for `url`."""
    if launch is not None and launch.browser is not None:
        return Launch([*launch.browser, url], inline=False)
    return Launch([], inline=False, url=url, use_webbrowser=display)


def plan_launch(  # noqa: PLR0913
    target: Target,
    *,
    root: Path,
    qualified: str,
    bare: str,
    links: list[str],
    link: int,
    launch: LaunchTable | None,
    environ: Mapping[str, str],
    display: bool,
    platform: str = sys.platform,
) -> Launch:
    """Return the launch of `target` on a task at `root`; nothing runs.

    Args:
        target: What to open: the browser, claude, or a shell.
        root: The repo root the program starts in.
        qualified: The task's id with its project.
        bare: The task's id without the project.
        links: The task's web links.
        link: Which link the browser opens, from 1.
        launch: The registry's `[launch]` table, or `None`.
        environ: The environment to read.
        display: Whether a local browser can open.
        platform: The platform name; replaced in tests.

    Returns:
        The planned launch.
    """
    if target is Target.browser:
        return _in_browser(_pick_link(links, link), launch, display=display)
    if target is Target.claude:
        program = ["claude", claude_prompt(qualified, bare)]
        return _in_terminal(program, root, launch, environ, beside=False)
    program = [shell_for(environ, platform)]
    return _in_terminal(program, root, launch, environ, beside=True)


def capture_output(argv: list[str], cwd: Path) -> str:
    """Run `argv` from `cwd` to its end and return what it printed, stripped.

    Args:
        argv: The command, which must finish at once, as `tmux split-window` does.
        cwd: The directory to run it in.

    Returns:
        Its standard output, without the trailing newline.
    """
    done = subprocess.run(  # noqa: S603 - an argv list built by plan_launch, never a shell
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=CAPTURE_SECONDS,
    )
    return done.stdout.strip()


def start(  # noqa: PLR0913 - each injected runner has its default
    launch: Launch,
    cwd: Path,
    *,
    popen: Callable[..., object] = subprocess.Popen,
    run: Callable[..., object] = subprocess.run,
    browser: Callable[[str], object] = webbrowser.open,
    capture: Callable[[list[str], Path], str] = capture_output,
) -> str | None:
    """Start `launch` from `cwd`: detached and silent, inline, in the browser, or as a tmux pane.

    A detached program gets no stdin or stdout of ours, so its noise never lands on the TUI's
    screen or in a command's JSON. A program that cannot start raises `LaunchError`.

    Args:
        launch: The planned launch.
        cwd: The directory to start it in.
        popen: Starts a detached program; replaced in tests.
        run: Runs an inline program; replaced in tests.
        browser: Opens a URL in the browser; replaced in tests.
        capture: Runs a tmux split and returns what it printed; replaced in tests.

    Returns:
        The id of the tmux pane a `reports_pane` launch opened, else None.

    Raises:
        LaunchError: When the program cannot be started.
    """
    if launch.use_webbrowser and launch.url is not None:
        browser(launch.url)
        return None
    if not launch.argv:
        return None
    try:
        if launch.reports_pane:
            return capture(launch.argv, cwd) or None
        if launch.inline:
            run(launch.argv, cwd=cwd, check=False)
            return None
        quiet = subprocess.DEVNULL
        popen(launch.argv, cwd=cwd, stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LaunchError(launch.argv[0], error) from error
    return None
