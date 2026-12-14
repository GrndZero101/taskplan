"""The files outside `tasks.jsonl` that name a renumbered task: its events, its docs, its output.

`renumbering.renumber` moves the task inside the transaction; `move_files` then follows it, still
inside the transaction and under the store's lock, once every task change has validated:

1. `relink_docs`: each doc in `.plan/docs/` whose `tasks` names the old id names the new one, and
   the transaction records a `renumber` event on the doc.
2. `move_output`: in `verify_output = "local"` mode the task's output file, `.plan/.verify/<ID>.txt`,
   is renamed after the new id, as `last_verify.output_file` already says.
3. `rewrite_events`: in `events.jsonl`, each line whose target is the old id is rewritten to the
   new one (`rewrite_event_lines`), the `id` in its before and after too, so `tp store log --task NEW`
   shows the task's whole history. Every other line is left as written, byte for byte, so the
   merge driver's union of lines (`merge_events.py`) still matches them.

The log is otherwise append-only; this is the one rewrite of history `tp` makes, and only of the
renumbered task's own lines. A file rewritten here is written before the transaction commits, so a
failure in between leaves it naming an id `tasks.jsonl` does not yet hold.
"""

import dataclasses
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .atomic import atomic_write_text
from .docs import DocStore
from .models import Doc
from .renumbering import RENUMBER_ACTION, Renumbered
from .store import StorePaths, Transaction, dump_line, parse_events

EVENT_SIDES = ("before", "after")


@dataclasses.dataclass(frozen=True)
class MovedFiles:
    """What `move_files` rewrote: the docs, and how many of the task's own events."""

    docs: list[str]
    events: int


def _rewritten_line(line: str, old_id: str, new_id: str) -> str:
    """Return one event line retargeted from `old_id` to `new_id`, or the line as it was."""
    if not line.strip():
        return line
    data: dict[str, Any] = json.loads(line)
    if data.get("target") != old_id:
        return line
    data["target"] = new_id
    for side in EVENT_SIDES:
        payload = data.get(side)
        if isinstance(payload, dict) and payload.get("id") == old_id:
            payload["id"] = new_id
    return dump_line(data)


def rewrite_event_lines(text: str, old_id: str, new_id: str) -> tuple[str, int]:
    """Return the text of `events.jsonl` with the events of `old_id` retargeted to `new_id`.

    Args:
        text: The file's text, every line a valid event.
        old_id: The id the task had.
        new_id: The id it has now.

    Returns:
        The new text, every line ending in a newline, and how many lines changed.
    """
    lines: list[str] = []
    changed = 0
    for line in text.splitlines():
        rewritten = _rewritten_line(line, old_id, new_id)
        if rewritten != line:
            changed += 1
        lines.append(rewritten)
    return "".join(f"{line}\n" for line in lines), changed


def rewrite_events(path: Path, old_id: str, new_id: str) -> int:
    """Retarget the events of `old_id` in the log at `path`; the caller holds the store's lock.

    Args:
        path: The store's `events.jsonl`.
        old_id: The id the task had.
        new_id: The id it has now.

    Returns:
        How many events were rewritten; the file is left alone when none were.

    Raises:
        TpError: `E_CORRUPT` when a line of the log is not a valid event.
    """  # noqa: DOC502 - raised by `parse_events`, before anything is written
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8")
    parse_events(text, path)
    rewritten, changed = rewrite_event_lines(text, old_id, new_id)
    if changed:
        atomic_write_text(path, rewritten)
    return changed


def _relinked(doc: Doc, old_id: str, new_id: str, stamp: datetime) -> Doc:
    """Return `doc` with `old_id` in its tasks replaced by `new_id`."""
    tasks: list[str] = []
    for task_id in doc.tasks:
        tasks.append(new_id if task_id == old_id else task_id)
    return Doc.model_validate({**doc.model_dump(), "tasks": tasks, "updated_at": stamp})


def relink_docs(tx: Transaction, docs: DocStore, old_id: str, new_id: str) -> list[str]:
    """Rewrite each doc linking `old_id` to link `new_id`, recording an event on each.

    Args:
        tx: The open transaction, which records the events and gives the time.
        docs: The store's docs.
        old_id: The id the task had.
        new_id: The id it has now.

    Returns:
        The ids of the docs rewritten, in id order.
    """
    changed: list[str] = []
    for doc_file in docs.all():
        if old_id not in doc_file.doc.tasks:
            continue
        before = list(doc_file.doc.tasks)
        doc_file.doc = _relinked(doc_file.doc, old_id, new_id, tx.now())
        docs.save(doc_file)
        tx.record(
            RENUMBER_ACTION, doc_file.doc.id, {"tasks": before}, {"tasks": doc_file.doc.tasks}
        )
        changed.append(doc_file.doc.id)
    return changed


def move_output(root: Path, moved: Renumbered) -> None:
    """Rename the task's local verify output file after its new id, when it has one on disk.

    Args:
        root: The repo root, which `last_verify.output_file` is relative to.
        moved: The task before and after its move.
    """
    before = moved.before.last_verify
    after = moved.task.last_verify
    if before is None or after is None or before.output_file is None:
        return
    if after.output_file is None or after.output_file == before.output_file:
        return
    source = root / before.output_file
    if source.is_file():
        source.replace(root / after.output_file)


def move_files(tx: Transaction, paths: StorePaths, docs: DocStore, moved: Renumbered) -> MovedFiles:
    """Make the docs, output file and events of a renumbered task follow it to its new id.

    Args:
        tx: The open transaction the task was renumbered in.
        paths: The store's paths.
        docs: The store's docs.
        moved: The task before and after its move.

    Returns:
        The docs rewritten and the number of the task's events retargeted.
    """
    doc_ids = relink_docs(tx, docs, moved.old, moved.new)
    move_output(paths.root, moved)
    events = rewrite_events(paths.events, moved.old, moved.new)
    return MovedFiles(docs=doc_ids, events=events)
