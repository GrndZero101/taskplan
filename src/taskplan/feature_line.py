"""The `features = [...]` line of `.plan/config.toml`, kept in step with the store's data.

The store calls `planned_config_text` on every write, before it writes the tasks: when the
registered features the tasks use (`features.data_features_used`) differ from the line, it returns
the file's new text, which the store writes first, so a guard is in place before the data that
needs it. Only that line changes: every other line, comments included, is kept byte for byte. A
store whose data uses no registered feature never gets the key, and loses it once nothing needs it.

Flow of `planned_config_text`: read the file (`_current_features`), and when the line must change,
`set_features_line` replaces it (`_LINE`), inserts it before the first table header, or removes
it. The result is parsed again and must hold exactly the planned list with every other value
unchanged (`_check_edit`); a file laid out so that the edit cannot be made cleanly is refused with
a hint rather than rewritten.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

from .errors import ErrorCode, TpError
from .graph import Problem

FEATURES_KEY = "features"
# The whole `features = [...]` assignment, across lines if it spans them, and its line end.
_LINE = re.compile(r"^[ \t]*features[ \t]*=[ \t]*\[[^\]]*\][^\n]*(?:\n|\Z)", re.MULTILINE)
_TABLE_HEADER = re.compile(r"^[ \t]*\[", re.MULTILINE)


def render_line(names: list[str]) -> str:
    """Return the `features = [...]` line for `names`, with its newline.

    Args:
        names: The feature names to list.

    Returns:
        The line, ending in a newline.
    """
    quoted = ", ".join(f'"{name}"' for name in names)
    return f"{FEATURES_KEY} = [{quoted}]\n"


def _insert(text: str, line: str) -> str:
    """Return `text` with `line` added among the top-level keys, before any table."""
    header = _TABLE_HEADER.search(text)
    if header is None:
        separator = "" if not text or text.endswith("\n") else "\n"
        return text + separator + line
    return text[: header.start()] + line + text[header.start() :]


def set_features_line(text: str, names: list[str]) -> str:
    """Return `text` with its features line set to `names`, or removed when `names` is empty.

    Args:
        text: The config file's text.
        names: The feature names the line should list.

    Returns:
        The text with the line replaced, added before any table, or removed.
    """
    match = _LINE.search(text)
    if match is None:
        return _insert(text, render_line(names)) if names else text
    replacement = render_line(names) if names else ""
    return text[: match.start()] + replacement + text[match.end() :]


def _parse(text: str, path: Path) -> dict[str, Any]:
    """Return the parsed TOML of `text`, naming `path` when it is not valid.

    Raises:
        TpError: `E_VALIDATION` when `text` is not valid TOML.
    """
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        msg = f"config file {path} is not valid TOML: {exc}"
        raise TpError(ErrorCode.E_VALIDATION, msg, hint="fix the file by hand") from exc


def _check_edit(before: dict[str, Any], after_text: str, names: list[str], path: Path) -> None:
    """Raise unless `after_text` holds `names` as its features and every other value unchanged.

    Raises:
        TpError: `E_VALIDATION` when the edit would change another setting.
    """
    after = _parse(after_text, path)
    expected = {key: value for key, value in before.items() if key != FEATURES_KEY}
    if names:
        expected[FEATURES_KEY] = names
    if after == expected:
        return
    msg = f"cannot update the `features` line of {path} without changing other settings"
    raise TpError(
        ErrorCode.E_VALIDATION,
        msg,
        details={"path": str(path), "features": names},
        hint="put `features = [...]` on one line among the top-level keys, before any [table]",
    )


def planned_config_text(path: Path, used: list[str]) -> str | None:
    """Return the config file's new text when its features line must become `used`, else None.

    Args:
        path: The config file.
        used: The feature names the data uses.

    Returns:
        The new text, or None when the file already lists `used` or there is nothing to list.
    """
    if not path.is_file():
        return render_line(used) if used else None
    text = path.read_text(encoding="utf-8")
    current = _parse(text, path)
    if current.get(FEATURES_KEY, []) == used:
        return None
    updated = set_features_line(text, used)
    _check_edit(current, updated, used, path)
    return updated


def drift_problem(path: Path, used: list[str]) -> Problem | None:
    """Return a `features-drift` problem when the features line of `path` is not `used`.

    Args:
        path: The config file.
        used: The feature names the data uses.

    Returns:
        The problem, or None when the line matches `used`.
    """
    listed = read_features(path)
    if listed == used:
        return None
    message = (
        f"the features line lists {listed or 'nothing'} but the data uses {used or 'nothing'}; "
        "the next tp write corrects it"
    )
    return Problem("features-drift", path.name, message)


def read_features(path: Path) -> list[str]:
    """Return the features line of the config file at `path`; [] when it has none.

    Args:
        path: The config file.

    Returns:
        The listed feature names, empty when the file or the line is missing.
    """
    if not path.is_file():
        return []
    value = _parse(path.read_text(encoding="utf-8"), path).get(FEATURES_KEY, [])
    return [str(name) for name in value] if isinstance(value, list) else []
