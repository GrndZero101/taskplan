"""Shared output plumbing: the two consoles, the JSON envelope, and human-readable errors.

Data goes to stdout; anything decorative or human-facing goes to stderr. With `--json` (or
`TP_JSON=1`) every command writes exactly one object to stdout, `{"ok": true, "data": ...}` or
`{"ok": false, "error": {...}}`, written directly rather than through rich so no console setting
can break it. Without it, commands print rich renderables; rich drops colour and decoration on
its own when stdout is not a terminal.

Why two consoles: .claude/skills/python-cli-typer/reference/output.md.
"""

import dataclasses
import json
import sys
from typing import Any

from pydantic_core import to_jsonable_python
from rich.console import Console, RenderableType
from rich.panel import Panel
from rich.text import Text

from .errors import TpError

out = Console()  # data only — stdout
err = Console(stderr=True)  # progress, status, human-facing errors


def write_json(payload: dict[str, Any]) -> None:
    """Write one JSON object and a newline to stdout.

    Args:
        payload: The object to write; pydantic models and dataclasses in it are converted.
    """
    text = json.dumps(to_jsonable_python(payload), ensure_ascii=False)
    sys.stdout.write(text + "\n")


@dataclasses.dataclass(frozen=True)
class Emitter:
    """Writes a command's result in the mode the run asked for."""

    json_mode: bool = False
    quiet: bool = False
    # The store a command aimed at another project acts on; in the JSON envelope as `target`.
    target: dict[str, str | None] | None = None

    def _envelope(self, data: object) -> dict[str, Any]:
        """Return the success envelope, naming the target store when there is one."""
        envelope: dict[str, Any] = {"ok": True, "data": data}
        if self.target is not None:
            envelope["target"] = self.target
        return envelope

    def ok(
        self, data: object, human: RenderableType | None = None, brief: str | None = None
    ) -> None:
        """Report success.

        JSON mode writes `data` in the envelope. Otherwise `--quiet` writes only `brief` (such as
        a new id) and the normal mode writes `human`, falling back to `brief`.

        Args:
            data: The result, written in the envelope in JSON mode.
            human: The renderable a person sees, if any.
            brief: The one-line form, such as a new id, if any.
        """
        if self.json_mode:
            write_json(self._envelope(data))
            return
        if self.quiet:
            if brief is not None:
                sys.stdout.write(brief + "\n")
            return
        if human is not None:
            out.print(human)
            return
        if brief is not None:
            sys.stdout.write(brief + "\n")

    def text(self, data: object, text: str) -> None:
        """Report success whose human form is plain text, such as markdown, written verbatim.

        Args:
            data: The result, written in the envelope in JSON mode.
            text: The text written otherwise, a newline added if it lacks one.
        """
        if self.json_mode:
            write_json(self._envelope(data))
            return
        sys.stdout.write(text if text.endswith("\n") or not text else text + "\n")


def report_error(error: TpError, *, json_mode: bool, console: Console = err) -> int:
    """Report `error` as a JSON envelope or on stderr; return its exit code.

    Args:
        error: The failure to report.
        json_mode: Whether to write the JSON error envelope to stdout instead.
        console: The console a person's error is printed to, stderr by default.

    Returns:
        The error's exit code.
    """
    if json_mode:
        write_json({"ok": False, "error": error.to_json()})
    else:
        print_error(error.message, error.hint, console=console)
    return error.exit_code


def error_panel(message: str, hint: str | None = None) -> Panel:
    """Return an error as typer draws its own: a red panel titled Error, the hint below.

    Args:
        message: What failed.
        hint: What to try, shown below the message when given.

    Returns:
        A rich panel holding the message and hint.
    """
    text = Text(message)
    if hint:
        text.append("\n")
        text.append("Hint: ", style="bold yellow")
        text.append(hint)
    return Panel(text, title="Error", title_align="left", border_style="red")


def print_error(message: str, hint: str | None = None, console: Console = err) -> None:
    """Print an error for a person: a panel at a terminal, plain lines anywhere else.

    A log or a pipe gets `Error: ...` on one line, never wrapped, so a path in it can be
    copied and a test can match it. The hint says what to try.

    Args:
        message: What failed.
        hint: What to try, shown after the message when given.
        console: The console to print to, stderr by default.
    """
    if console.is_terminal:
        console.print(error_panel(message, hint))
        return
    console.file.write(f"Error: {message}\n")
    if hint:
        console.file.write(f"Hint: {hint}\n")
