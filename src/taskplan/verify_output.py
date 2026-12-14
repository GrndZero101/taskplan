"""Where a verify run's output tail is kept: in the store, in a local file, or nowhere.

`tasks.jsonl` and `events.jsonl` are committed, and the event log is append-only, so an output
tail stored there is in git history for good. A project whose test output can carry values that
must not enter the repository sets `verify_output`:

- `store` (the default): the tail is kept in `last_verify.output_tail`, as in 0.1.0.
- `local`: the tail goes to `.plan/.verify/<ID>.txt`, which `.plan/.gitignore` lists;
  `last_verify` keeps the exit code, timing and `output_file`, with `output_tail` empty.
- `none`: no tail is kept anywhere; `last_verify` says so with `output_dropped`.

Flow: the gate runs the command, then `keep` turns the full result into the one to record, writing
the local file when asked. The full tail still goes to the caller in `E_VERIFY_FAILED`'s details
on stdout, which is not committed. In the two private modes the transaction also passes every
event's before and after through `redact_diff`, so a tail stored before the switch is not copied
into the log again. `scrub` blanks the tails already in `tasks.jsonl` (`tp store scrub-output`); it
cannot rewrite the history of `events.jsonl`.
"""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

from .init_store import ensure_gitignore_lines
from .models import Task, VerifyResult
from .store import StorePaths, atomic_write_text

VERIFY_DIR_LINE = ".verify/"
type Redactor = Callable[[dict[str, Any]], dict[str, Any]]


class OutputMode(StrEnum):
    """Where `verify_output` keeps a verify run's output tail."""

    store = "store"
    local = "local"
    none = "none"


def output_path(paths: StorePaths, task_id: str) -> Path:
    """Return the local file holding `task_id`'s last verify output.

    Args:
        paths: The store's paths.
        task_id: The id of the task.

    Returns:
        The path of the output file.
    """
    return paths.verify_dir / f"{task_id}.txt"


def write_local(paths: StorePaths, task_id: str, text: str) -> str:
    """Write `text` to the task's local output file, ignored by git; return its repo path.

    Args:
        paths: The store's paths.
        task_id: The id of the task.
        text: The output to write.

    Returns:
        The file's path relative to the repo root, with `/` separators.
    """
    ensure_gitignore_lines(paths.gitignore, (VERIFY_DIR_LINE,))
    path = output_path(paths, task_id)
    atomic_write_text(path, text)
    return path.relative_to(paths.root).as_posix()


def keep(result: VerifyResult, mode: OutputMode, paths: StorePaths, task_id: str) -> VerifyResult:
    """Return the result to record for `mode`, writing the local file in `local` mode.

    Args:
        result: The verify result as it ran.
        mode: Where the output tail is kept.
        paths: The store's paths.
        task_id: The id of the task.

    Returns:
        `result` as is for `store`, else a copy with the tail blanked.
    """
    if mode is OutputMode.store:
        return result
    if mode is OutputMode.local:
        where = write_local(paths, task_id, result.output_tail)
        return result.model_copy(update={"output_tail": "", "output_file": where})
    return result.model_copy(update={"output_tail": "", "output_dropped": True})


def _redact_result(value: object) -> object:
    """Return a `last_verify` value with a non-empty output tail replaced by its length."""
    if not isinstance(value, dict):
        return value
    tail = value.get("output_tail")
    if not isinstance(tail, str) or not tail:
        return value
    return {**value, "output_tail": f"[redacted: {len(tail)} characters]"}


def redact_diff(diff: dict[str, Any]) -> dict[str, Any]:
    """Return an event's before or after with any `last_verify` output tail redacted.

    Args:
        diff: The event's before or after mapping.

    Returns:
        `diff`, with the output tail replaced by its length when it had one.
    """
    if "last_verify" not in diff:
        return diff
    return {**diff, "last_verify": _redact_result(diff["last_verify"])}


def redactor(mode: OutputMode) -> Redactor | None:
    """Return the event redactor for `mode`: none when tails are stored anyway.

    Args:
        mode: Where the output tail is kept.

    Returns:
        `redact_diff`, or None for `store` mode.
    """
    return None if mode is OutputMode.store else redact_diff


def scrub(task: Task, mode: OutputMode, paths: StorePaths) -> Task | None:
    """Return `task` with its stored output tail blanked, or None when it has none.

    In `local` mode the tail moves to the task's local file rather than being lost.

    Args:
        task: The task to scrub.
        mode: Where the output tail is kept.
        paths: The store's paths.

    Returns:
        The updated task, or None when it has no stored tail.
    """
    result = task.last_verify
    if result is None or not result.output_tail:
        return None
    changes: dict[str, object] = {"output_tail": ""}
    if mode is OutputMode.local:
        changes["output_file"] = write_local(paths, task.id, result.output_tail)
    return task.updated({"last_verify": result.model_copy(update=changes)})
