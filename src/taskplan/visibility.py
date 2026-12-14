"""Visibility: which projects a store may name in what it commits, and the origin it records.

A store declares `visibility = "private"` in its `.plan/config.toml`. Unset, it counts as public,
so a public repository needs no setting to be protected. Two rules follow from it:

- `check_wait`: a store may name project P in a `waits_on` entry only when the store is private,
  or P is public. A target whose visibility cannot be read counts as private.
- `visible_origin`: a foreign write from a private store into a public one records its `origin`
  as "external", never the private store's name.

`home_visibility` reads the visibility of the store a command came from, from its working tree;
the target's comes from its own settings.
"""

import tomllib
from pathlib import Path
from typing import Literal

from .errors import ErrorCode, TpError

type Visibility = Literal["public", "private"]
PUBLIC: Visibility = "public"
PRIVATE: Visibility = "private"
EXTERNAL = "external"
VISIBILITY_KEY = "visibility"


def may_name(store: Visibility, target: Visibility | None) -> bool:
    """Return True when a store of visibility `store` may name a project of visibility `target`.

    `target` is None when it cannot be read, which counts as private.

    Args:
        store: The visibility of the store that would name the project.
        target: The visibility of the named project, or `None` when unreadable.

    Returns:
        `True` when the store is private or the target is public.
    """
    return store == PRIVATE or target == PUBLIC


def check_wait(store: Visibility, target_name: str, target: Visibility | None) -> None:
    """Raise `E_VISIBILITY` unless a store of visibility `store` may wait on `target_name`.

    Args:
        store: The visibility of the store that holds the wait.
        target_name: The project the wait names.
        target: The target's visibility, or `None` when unreadable.

    Raises:
        TpError: `E_VISIBILITY` when a public store would name a private or unreadable project.
    """
    if may_name(store, target):
        return
    shown = "cannot be read" if target is None else "is private"
    raise TpError(
        ErrorCode.E_VISIBILITY,
        f"this store is public, and project {target_name} {shown}",
        details={"project": target_name, "visibility": target},
        hint="a public store may wait only on public projects; set visibility in the right store",
    )


def visible_origin(origin: str, caller: Visibility, target: Visibility) -> str:
    """Return the `origin` to record: "external" for a private caller writing into a public store.

    Args:
        origin: The caller's own name.
        caller: The visibility of the store the command came from.
        target: The visibility of the store being written.

    Returns:
        `"external"` for a private caller and a public target, otherwise `origin`.
    """
    if caller == PRIVATE and target == PUBLIC:
        return EXTERNAL
    return origin


def home_visibility(home: Path) -> Visibility:
    """Return the visibility the store at `home` declares in its config file; public when unset.

    Args:
        home: The root of the store.

    Returns:
        `"public"` or `"private"`.

    Raises:
        TpError: `E_VALIDATION` when the config file is not valid TOML or names another value.
    """
    config = home / ".plan" / "config.toml"
    if not config.is_file():
        return PUBLIC
    try:
        values = tomllib.loads(config.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise TpError(
            ErrorCode.E_VALIDATION,
            f"config file {config} is not valid TOML: {exc}",
            hint="fix .plan/config.toml",
        ) from exc
    value = values.get(VISIBILITY_KEY, PUBLIC)
    if value == PRIVATE:
        return PRIVATE
    if value == PUBLIC:
        return PUBLIC
    raise TpError(
        ErrorCode.E_VALIDATION,
        f'config file {config}: visibility must be "public" or "private", got {value!r}',
        hint='set visibility = "private", or remove the line for public',
    )
