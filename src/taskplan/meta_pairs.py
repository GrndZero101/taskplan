"""Reading a task's `meta` from `key=value` text: `--meta` on the command line, or a bulk file.

`parse_meta` splits each pair and keeps the type of a value that is valid JSON (`_meta_value`).
`meta_mapping` lets a bulk file give `meta` either way: a mapping as is, or a list of `key=value`
strings, the shape `--meta` takes, turned into one.
"""

import json
from typing import Any

from .errors import ErrorCode, TpError


def parse_meta(pairs: list[str]) -> tuple[tuple[str, Any], ...]:
    """Parse `k=v` pairs; a value that is valid JSON (`3`, `true`, `[1]`) keeps its type.

    Args:
        pairs: The `key=value` strings, as `--meta` gives them.

    Returns:
        Each `(key, value)` in order, with the key stripped.

    Raises:
        TpError: `E_USAGE` when a pair has no `=` or an empty key.
    """
    parsed: list[tuple[str, Any]] = []
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key.strip():
            raise TpError(
                ErrorCode.E_USAGE,
                f"--meta expects key=value, got {pair!r}",
                hint="--meta owner=alice",
            )
        parsed.append((key.strip(), _meta_value(raw)))
    return tuple(parsed)


def _meta_value(raw: str) -> Any:  # noqa: ANN401 - a meta value is any JSON value
    """Return `raw` parsed as JSON when it is valid JSON, else the string itself."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def meta_mapping(value: object) -> object:
    """Return a list of `key=value` strings as a mapping; anything else unchanged, for pydantic.

    Args:
        value: The `meta` as given: a mapping, or a list of `key=value` strings.

    Returns:
        A dict when `value` is a list, otherwise `value` as it came.

    Raises:
        ValueError: When the list holds an item that is not a `key=value` string.
    """
    if not isinstance(value, list):
        return value
    pairs: list[str] = []
    for item in value:
        is_pair = isinstance(item, str) and item.partition("=")[0].strip() and "=" in item
        if not is_pair:
            msg = f"meta as a list holds key=value strings, got {item!r}; or give a mapping"
            raise ValueError(msg)
        pairs.append(item)
    return dict(parse_meta(pairs))
