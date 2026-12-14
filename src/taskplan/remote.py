"""Reading another project's plan: what its `main_ref` has committed, and what its tree holds.

`read_committed` is what `waits_on` trusts. It resolves the name through the registry
(`projects.project_root`), learns the project's `main_ref` from its working tree's config file,
then reads `.plan/config.toml` and `.plan/tasks.jsonl` as committed on that ref with
`git show REF:PATH` (`_show`), so a task done only on a branch, or not yet committed, releases no
one. Any step that fails makes the project `Unavailable`, with the reason, rather than raising.

`working_ids` reads the ids in the project's working tree instead, for `tp task add --wait` and
`tp store check`, which ask only whether a task exists at all.
"""

import dataclasses
import subprocess
import tomllib
from pathlib import Path

from loguru import logger

from .changes import plan_prefix, repository
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git
from .models import Status
from .projects import project_root
from .store import Store, parse_tasks
from .visibility import PRIVATE, PUBLIC, Visibility

DEFAULT_MAIN_REF = "main"


@dataclasses.dataclass(frozen=True)
class Committed:
    """A project's plan as its `main_ref` holds it."""

    name: str
    root: Path
    main_ref: str
    visibility: Visibility | None
    statuses: dict[str, Status]


@dataclasses.dataclass(frozen=True)
class Unavailable:
    """A project whose plan cannot be read on this host, and why."""

    name: str
    reason: str


def _working_main_ref(root: Path) -> str:
    """Return the `main_ref` the project's working-tree config file names, or the default.

    Raises:
        TpError: `E_VALIDATION` when the config file is not valid TOML.
    """
    config = root / ".plan" / "config.toml"
    if not config.is_file():
        return DEFAULT_MAIN_REF
    try:
        values = tomllib.loads(config.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise TpError(
            ErrorCode.E_VALIDATION, f"config file {config} is not valid TOML: {exc}"
        ) from exc
    value = values.get("main_ref", DEFAULT_MAIN_REF)
    return value if isinstance(value, str) and value else DEFAULT_MAIN_REF


def _show(top: Path, ref: str, path: str, git: Runner) -> str | None:
    """Return the text of `path` as committed on `ref`, or None when it is not there."""
    result = run_git(top, ["show", f"{ref}:{path}"], git)
    if result is None or result.returncode != 0:
        return None
    return result.stdout


def _ref_exists(top: Path, ref: str, git: Runner) -> bool:
    """Return True when `ref` names a commit in the repository at `top`."""
    result = run_git(top, ["rev-parse", "--verify", "-q", f"{ref}^{{commit}}"], git)
    return result is not None and result.returncode == 0


def _committed_visibility(text: str | None) -> Visibility | None:
    """Return the visibility a committed config file declares; None when it cannot be read."""
    if text is None:
        return PUBLIC
    try:
        value = tomllib.loads(text).get("visibility", PUBLIC)
    except tomllib.TOMLDecodeError as exc:
        logger.warning("a committed config.toml is not valid TOML, so counts as private: {}", exc)
        return None
    if value == PRIVATE:
        return PRIVATE
    return PUBLIC if value == PUBLIC else None


def _statuses(text: str | None, source: Path) -> dict[str, Status]:
    """Return each committed task's status by id; none when the file is not committed."""
    if text is None:
        return {}
    return {task.id: task.status for task in parse_tasks(text, source)}


def read_committed(name: str, git: Runner = subprocess.run) -> Committed | Unavailable:
    """Return project `name`'s plan as its `main_ref` holds it, or why it cannot be read.

    Args:
        name: The registered project name.
        git: Runs git; replaced in tests.

    Returns:
        The committed plan, or `Unavailable` with the reason it cannot be read.
    """
    try:
        root = project_root(name)
    except TpError as exc:
        return Unavailable(name, exc.message)
    top = repository(root, git)
    if top is None:
        return Unavailable(name, f"{root} is not in a git repository")
    try:
        main_ref = _working_main_ref(root)
    except TpError as exc:
        return Unavailable(name, exc.message)
    if not _ref_exists(top, main_ref, git):
        return Unavailable(name, f"{top} has no {main_ref}")
    prefix = plan_prefix(top, root)
    config_text = _show(top, main_ref, f"{prefix}config.toml", git)
    tasks_text = _show(top, main_ref, f"{prefix}tasks.jsonl", git)
    try:
        statuses = _statuses(tasks_text, root / ".plan" / "tasks.jsonl")
    except TpError as exc:
        return Unavailable(name, f"{main_ref}'s tasks.jsonl cannot be read: {exc.message}")
    visibility = _committed_visibility(config_text)
    return Committed(name, root, main_ref, visibility, statuses)


def working_ids(name: str) -> set[str] | Unavailable:
    """Return the ids of every task in project `name`'s working tree, or why it cannot be read.

    Args:
        name: The registered project name.

    Returns:
        The task ids, or `Unavailable` with the reason the store cannot be read.
    """
    try:
        root = project_root(name)
        return {task.id for task in Store.at(root).load_tasks()}
    except TpError as exc:
        return Unavailable(name, exc.message)
