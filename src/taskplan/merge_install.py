"""Installing `tp merge-file` as git's merge driver for the plan files, and noticing it missing.

`install_merge_driver`, which every form of `tp init` runs, does nothing outside a git repository
(`changes.repository`). Inside one it takes two steps, each recording in a `DriverResult` what it
created, updated or left alone:

1. `_ensure_attributes` appends to the `.gitattributes` at the repository's top level each line
   of `attribute_lines` that it lacks: one per plan file, naming the file by its `/`-separated path
   from the top (`changes.plan_prefix`) and its driver, `merge=tp-tasks` or `merge=tp-events`. A
   line already naming that file and that driver counts, however it is spaced.
2. `_ensure_config` sets `merge.<driver>.name` and `merge.<driver>.driver` in the clone's own
   configuration (`git config --local`), which git does not version and every worktree of the
   clone shares. The driver line is `driver_line`: the command, by default `tp merge-file`, then
   the plan file and git's `%O %A %B`.

`missing_drivers` is the other way round: it asks git which `merge=` attribute each plan file
carries (`git check-attr`), the same lookup a merge makes, and returns each `tp-` driver the
clone's configuration lacks. Such a clone merges the plan as text, which conflicts.
`missing_driver_problems` phrases them as `tp store check`'s `merge-driver-missing` warnings.
"""

import dataclasses
import re
import subprocess
from pathlib import Path

from loguru import logger

from .changes import plan_prefix, repository
from .errors import ErrorCode, TpError
from .gitinfo import Runner, run_git
from .graph import Problem

DRIVER_COMMAND = "tp merge-file"
DRIVER_PREFIX = "tp-"
ATTRIBUTES_FILE = ".gitattributes"
MISSING_CODE = "merge-driver-missing"
# `git check-attr -z` prints each answer as path, attribute and value, each ended by a NUL.
CHECK_ATTR_FIELDS = 3
# Whitespace ends a `.gitattributes` pattern; this glob class matches it instead.
SPACE_PATTERN = "[[:space:]]"
_SPACE = re.compile(r"\s")


@dataclasses.dataclass(frozen=True)
class PlanDriver:
    """One plan file's merge driver: which file, the `tp merge-file` argument, and its name."""

    plan_file: str
    file_name: str
    description: str

    @property
    def name(self) -> str:
        """Return the driver's name, as `.gitattributes` and the git config spell it.

        Returns:
            `tp-` and the plan file, e.g. `tp-tasks`.
        """
        return f"{DRIVER_PREFIX}{self.plan_file}"


DRIVERS = (
    PlanDriver("tasks", "tasks.jsonl", "tp: merge .plan/tasks.jsonl task by task, field by field"),
    PlanDriver("events", "events.jsonl", "tp: merge .plan/events.jsonl as both sides' events"),
)


@dataclasses.dataclass
class DriverResult:
    """What installing the merge driver created, updated or left alone.

    `.gitattributes` is named relative to the repository's top level, and each git config key by
    its full name, e.g. `merge.tp-tasks.driver`.
    """

    created: list[str] = dataclasses.field(default_factory=list)
    updated: list[str] = dataclasses.field(default_factory=list)
    unchanged: list[str] = dataclasses.field(default_factory=list)

    def changed(self) -> list[str]:
        """Return what was created or updated, each config key marked as one.

        Returns:
            The file and `git config <key>` for each key, created ones first.
        """
        return [_label(name) for name in (*self.created, *self.updated)]


def _label(name: str) -> str:
    """Return `name` as `tp init` lists it: a config key prefixed `git config`."""
    return name if name == ATTRIBUTES_FILE else f"git config {name}"


def driver_line(plan_file: str, command: str = DRIVER_COMMAND) -> str:
    """Return the command line git runs to merge `plan_file`.

    Args:
        plan_file: `tasks` or `events`.
        command: The command that runs `tp merge-file`, as a shell would read it.

    Returns:
        The command, the plan file, then git's placeholders for base, ours and theirs.
    """
    return f"{command} {plan_file} %O %A %B"


def attribute_lines(top: Path, root: Path) -> list[str]:
    """Return the `.gitattributes` lines that give each plan file its driver, paths aligned.

    Args:
        top: The repository's top-level directory.
        root: The repo root holding `.plan/`.

    Returns:
        One line per plan file, e.g. `.plan/tasks.jsonl  merge=tp-tasks`. A space in the path,
        which would end the pattern, is written `[[:space:]]`.
    """
    prefix = _SPACE.sub(SPACE_PATTERN, plan_prefix(top, root))
    paths = [f"{prefix}{driver.file_name}" for driver in DRIVERS]
    width = max(len(path) for path in paths)
    return [
        f"{path:<{width}} merge={driver.name}" for path, driver in zip(paths, DRIVERS, strict=True)
    ]


def _has_line(existing: list[list[str]], line: str) -> bool:
    """Return True when a line of `existing`, split in words, names the same file and driver."""
    path, attribute = line.split()
    return any(words[:1] == [path] and attribute in words[1:] for words in existing)


def _ensure_attributes(top: Path, root: Path, result: DriverResult) -> None:
    """Append to the top-level `.gitattributes` each driver line it lacks; record what changed."""
    path = top / ATTRIBUTES_FILE
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    present = [line.split() for line in existing.splitlines()]
    missing = [line for line in attribute_lines(top, root) if not _has_line(present, line)]
    if not missing:
        result.unchanged.append(ATTRIBUTES_FILE)
        return
    separator = "" if not existing or existing.endswith("\n") else "\n"
    text = existing + separator + "".join(f"{line}\n" for line in missing)
    path.write_text(text, encoding="utf-8", newline="\n")
    (result.updated if existing else result.created).append(ATTRIBUTES_FILE)


def _config_value(top: Path, key: str, run: Runner) -> str | None:
    """Return a key of the clone's git configuration, or None when it is unset."""
    found = run_git(top, ["config", "--get", key], run)
    if found is None or found.returncode != 0:
        return None
    return found.stdout.strip()


def _set_config(top: Path, key: str, value: str, run: Runner) -> str | None:
    """Set `key` in the clone's own git configuration, unless it already holds `value`.

    Returns:
        The value before, or None when the key was unset.

    Raises:
        TpError: `E_GIT` when git cannot write the configuration.
    """
    current = _config_value(top, key, run)
    if current == value:
        return current
    written = run_git(top, ["config", "--local", key, value], run)
    if written is None or written.returncode != 0:
        output = (written.stderr or written.stdout).strip() if written is not None else ""
        raise TpError(
            ErrorCode.E_GIT,
            f"git could not set {key}: {output or 'git is not installed'}",
            details={"key": key, "value": value},
            hint=f"set it by hand: git config --local {key} '{value}'",
        )
    return current


def _ensure_config(top: Path, command: str, run: Runner, result: DriverResult) -> None:
    """Set each driver's name and command in the clone's git config; record what changed."""
    for driver in DRIVERS:
        wanted = {
            f"merge.{driver.name}.name": driver.description,
            f"merge.{driver.name}.driver": driver_line(driver.plan_file, command),
        }
        for key, value in wanted.items():
            before = _set_config(top, key, value, run)
            if before == value:
                result.unchanged.append(key)
            elif before is None:
                result.created.append(key)
            else:
                result.updated.append(key)


def install_merge_driver(
    root: Path, command: str = DRIVER_COMMAND, run: Runner = subprocess.run
) -> DriverResult | None:
    """Install `tp merge-file` as the merge driver of the plan files in the repository at `root`.

    Safe to run again: what is already there is left alone and reported as unchanged.

    Args:
        root: The repo root holding `.plan/`.
        command: The command that runs `tp merge-file`; a test points it at its own checkout.
        run: Runs git; replaced in tests.

    Returns:
        What was created, updated or left alone, or None outside a git repository.

    Raises:
        TpError: `E_GIT` when git cannot write the clone's configuration.
    """  # noqa: DOC502 - `_set_config`, which `_ensure_config` calls, raises it
    top = repository(root, run)
    if top is None:
        return None
    result = DriverResult()
    _ensure_attributes(top, root, result)
    _ensure_config(top, command, run, result)
    return result


def _named_drivers(output: str) -> list[str]:
    """Return the `tp-` drivers in `git check-attr -z merge` output, sorted, without repeats."""
    fields = output.split("\0")
    values = [fields[index + 2] for index in range(0, len(fields) - 2, CHECK_ATTR_FIELDS)]
    return sorted({value for value in values if value.startswith(DRIVER_PREFIX)})


def missing_drivers(root: Path, run: Runner = subprocess.run) -> list[str]:
    """Return the `tp-` merge drivers the plan files' attributes name but the clone lacks.

    Args:
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        The driver names, sorted; empty outside a git repository or when git cannot say.
    """
    top = repository(root, run)
    if top is None:
        return []
    prefix = plan_prefix(top, root)
    files = [f"{prefix}{driver.file_name}" for driver in DRIVERS]
    found = run_git(top, ["check-attr", "-z", "merge", "--", *files], run)
    if found is None or found.returncode != 0:
        logger.debug("cannot read the merge attribute of {}", files)
        return []
    named = _named_drivers(found.stdout)
    return [name for name in named if _config_value(top, f"merge.{name}.driver", run) is None]


def missing_driver_problems(root: Path, run: Runner = subprocess.run) -> list[Problem]:
    """Return a `merge-driver-missing` warning for each driver the clone lacks.

    Args:
        root: The repo root holding `.plan/`.
        run: Runs git; replaced in tests.

    Returns:
        One problem per missing driver, its target the driver's name.
    """
    return [
        Problem(
            MISSING_CODE,
            name,
            f"{ATTRIBUTES_FILE} names the merge driver {name}, which this clone's git "
            "configuration lacks, so git merges the plan as text and conflicts; "
            "run `tp init` to set it up",
        )
        for name in missing_drivers(root, run)
    ]
