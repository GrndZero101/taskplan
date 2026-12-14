"""Whether this `tp` may write to a store: its features line and its version floor.

Two settings can make a store refuse an older `tp`:

- `features`, the list `tp` keeps of the registered features the store's data uses
  (`features.py`). A name this `tp` does not know is `E_STORE_FEATURE`.
- `min_tp_version`, which a project sets on purpose. An installed `tp` older than it is
  `E_TP_TOO_OLD`.

Either way the store is still readable: `store_refusal` returns the error, the app callback logs
it as a warning, and `Store.transaction` raises it, so every command that writes is refused and
every command that only reads works. An unknown *setting* is refused outright, by every command,
when the settings load (`config_file.read_config_file`), which is what keeps any feature switched
on by a setting safe from an older `tp`.
"""

import re
from collections.abc import Sequence
from importlib import metadata

from .errors import ErrorCode, TpError
from .features import known_names

DIST_NAME = "taskplan"
UPGRADE_HINT = (
    "upgrade tp: `uv tool upgrade taskplan`, or reinstall it as docs/reference/install.md in "
    "the taskplan repository shows"
)


def installed_version() -> str:
    """Return the version of the installed `taskplan` package.

    Returns:
        The version string from the package metadata.
    """
    return metadata.version(DIST_NAME)


def parse_version(text: str) -> tuple[int, ...]:
    """Return a dotted version such as `0.3.0` as a tuple of numbers, trailing zeros dropped.

    Anything after the release numbers (`0.3.0.dev1`, `0.3.0+local`) is ignored.

    Args:
        text: The version string.

    Returns:
        The release numbers, with trailing zeros dropped so `1.0` equals `1`.

    Raises:
        ValueError: When `text` does not start with a dotted number.
    """
    release = re.match(r"\d+(\.\d+)*", text.strip())
    if release is None:
        msg = f"{text!r} is not a version; write one such as 0.3.0"
        raise ValueError(msg)
    numbers = [int(part) for part in release.group(0).split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def is_older(installed: str, minimum: str) -> bool:
    """Return True when `installed` is an older version than `minimum`.

    Args:
        installed: The installed version.
        minimum: The version the project asks for.

    Returns:
        True when `installed` sorts before `minimum`.
    """
    return parse_version(installed) < parse_version(minimum)


def _unknown_features(features: Sequence[str], minimum: str) -> TpError:
    """Return the `E_STORE_FEATURE` error for the features this `tp` does not know."""
    names = ", ".join(features)
    since = f"; the project asks for tp {minimum} or later" if minimum else ""
    return TpError(
        ErrorCode.E_STORE_FEATURE,
        f"this store uses {names}, which this tp ({installed_version()}) does not know: "
        f"a newer tp wrote it{since}. Reading works; writing is refused",
        details={"features": list(features), "introduced": None, "min_tp_version": minimum or None},
        hint=UPGRADE_HINT,
    )


def _too_old(installed: str, minimum: str) -> TpError:
    """Return the `E_TP_TOO_OLD` error for an installed `tp` older than the project asks."""
    return TpError(
        ErrorCode.E_TP_TOO_OLD,
        f"this project needs tp {minimum} or later and this is tp {installed}. "
        "Reading works; writing is refused",
        details={"min_tp_version": minimum, "installed": installed},
        hint=UPGRADE_HINT,
    )


def store_refusal(
    features: Sequence[str], minimum: str, installed: str | None = None
) -> TpError | None:
    """Return why this `tp` must not write to the store, or None when it may.

    Args:
        features: The feature names the store uses.
        minimum: The `tp` version the project asks for; empty for none.
        installed: The installed version; defaults to the package's own.

    Returns:
        `E_STORE_FEATURE` for a feature this `tp` does not know, `E_TP_TOO_OLD` for a version
        below `minimum`, or None.
    """
    unknown = [name for name in features if name not in known_names()]
    if unknown:
        return _unknown_features(unknown, minimum)
    if not minimum:
        return None
    version = installed or installed_version()
    return _too_old(version, minimum) if is_older(version, minimum) else None
