"""The merge of `events.jsonl`: the union of both sides' lines, in timestamp order. Never conflicts.

The file is append-only, so both sides hold the base's lines and differ only in what each
appended; the base is not needed. Flow of `merge_events_text`: each side's lines are checked as
events (`store.parse_events`, which names a bad line) and paired with their timestamps
(`event_lines`); `merge_event_lines` drops from theirs each line ours already holds, then merges
the two sequences by timestamp (`heapq.merge`), which keeps each side's own order and puts ours
first within one timestamp. Lines are written as the store wrote them, so a merge that changes
nothing gives back the same bytes.
"""

import collections
import dataclasses
import heapq
from datetime import datetime
from pathlib import Path

from .merge_sides import MergedFile, Sides
from .store import parse_events


@dataclasses.dataclass(frozen=True)
class EventLine:
    """One line of `events.jsonl`, as written, and the time of its event."""

    ts: datetime
    text: str


def merge_events_text(texts: Sides[str], sources: Sides[Path]) -> MergedFile:
    """Merge two sides of `events.jsonl` into their union, ordered by timestamp.

    Args:
        texts: The file's text in the base, ours and theirs; the base is not read.
        sources: Where each text came from, named in an error.

    Returns:
        The merged file text and its number of lines.
    """
    ours = event_lines(texts.ours, sources.ours)
    theirs = event_lines(texts.theirs, sources.theirs)
    merged = merge_event_lines(ours, theirs)
    text = "".join(f"{line.text}\n" for line in merged)
    return MergedFile(text=text, lines=len(merged))


def event_lines(text: str, source: Path) -> list[EventLine]:
    """Return the lines of `events.jsonl` with their timestamps, once each is a valid event.

    Args:
        text: The file's text.
        source: The file's path, named in an error.

    Returns:
        The non-blank lines, in file order.
    """
    events = parse_events(text, source)
    lines = [line for line in text.splitlines() if line.strip()]
    paired = zip(events, lines, strict=True)
    return [EventLine(ts=event.ts, text=line) for event, line in paired]


def merge_event_lines(ours: list[EventLine], theirs: list[EventLine]) -> list[EventLine]:
    """Return ours with the lines only theirs holds merged in by timestamp.

    Args:
        ours: Our side's lines, in file order.
        theirs: Their side's lines, in file order.

    Returns:
        Every line of ours, and each line of theirs ours lacks, ordered by timestamp; within one
        timestamp ours come first, and each side keeps its own order.
    """
    unmatched = collections.Counter(line.text for line in ours)
    added: list[EventLine] = []
    for line in theirs:
        if unmatched[line.text] > 0:
            unmatched[line.text] -= 1
            continue
        added.append(line)
    return list(heapq.merge(ours, added, key=_event_time))


def _event_time(line: EventLine) -> datetime:
    """Return the time a line's event happened, its sort key."""
    return line.ts
