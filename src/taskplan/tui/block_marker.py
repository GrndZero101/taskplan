"""The current-block marker: which code block of a runbook `c j`, `c k` and `c c` act on; no Textual.

`BlockMarker` is the block last copied or sent, and the task it belongs to; the app keeps one,
and `copy_actions.copy_block` and `send_actions.send_block` move it. On another task it counts as
before block 1 (`BlockMarker.on`). `step_block` turns a `Step` into the block number to act on, or
the sentence to say when there is none; `step_chords` builds a menu's `j`, `k`, `c` and `h` keys
from it, each labelled with the block it would take, for `detail_view.copy_chords` and
`send_actions.send_chords`. `h` takes the block the app found under the mouse or the selection
before the menu opened, or `NO_HOVERED_ACTION` when there was none.
"""

import dataclasses
from enum import StrEnum

from .keys import Chord

STEP_WIDTH = 40
NO_HOVERED_ACTION = "no_hovered_block"
NO_HOVERED = "no code block under the mouse or in the selection; point at one, then press h"


class Step(StrEnum):
    """Which block a step key takes, from the marker."""

    next = "next"
    previous = "previous"
    current = "current"


_STEP_KEYS: tuple[tuple[Step, str, str], ...] = (
    (Step.next, "j", "Next"),
    (Step.previous, "k", "Previous"),
    (Step.current, "c", "Current"),
)


@dataclasses.dataclass(frozen=True)
class BlockMarker:
    """The block last copied or sent, by number from 1, and its task's qualified id."""

    task: str = ""
    number: int = 0

    def on(self, task: str) -> int:
        """Return the marked block's number on `task`; 0, before block 1, on any other task.

        Args:
            task: The qualified id of the task under the cursor.

        Returns:
            The number, or 0.
        """
        return self.number if self.task == task else 0


def step_block(marker: BlockMarker, task: str, step: Step, count: int) -> int | str:
    """Return the block number `step` takes on `task`, or the sentence to say when none.

    Args:
        marker: The current-block marker.
        task: The qualified id of the task under the cursor.
        step: Next, previous, or the current block again.
        count: How many code blocks the task's runbook has.

    Returns:
        A block number from 1, or why the step has no block.
    """
    if count == 0:
        return "this task's runbook has no code block"
    at = min(marker.on(task), count)
    if step is Step.current:
        return at or 1
    if step is Step.next:
        return at + 1 if at < count else f"block {count} is the last; c k goes back"
    return at - 1 if at > 1 else "block 1 is the first; c j goes on"


def _cut(text: str) -> str:
    """Return `text` cut to STEP_WIDTH characters, its last one `…` when cut."""
    return text if len(text) <= STEP_WIDTH else f"{text[: STEP_WIDTH - 1]}…"


def _first_line(blocks: list[str], number: int) -> str:
    """Return block `number`'s label: its number and first line."""
    first = blocks[number - 1].split("\n")[0]
    return f"block {number}: {_cut(first)}"


def step_chords(
    verb: str, marker: BlockMarker, task: str, blocks: list[str], hovered: int | None
) -> list[Chord]:
    """Return a menu's `j`, `k`, `c` and `h` keys, each labelled with the block it takes.

    Args:
        verb: The action's verb, `copy` or `send`: `j` runs `{verb}_step('next')`.
        marker: The current-block marker.
        task: The qualified id of the task under the cursor.
        blocks: The task's code blocks, as written.
        hovered: The block under the mouse or the selection, or None.

    Returns:
        The four chords; a step with no block says why in its label.
    """
    chords: list[Chord] = []
    for step, key, title in _STEP_KEYS:
        taken = step_block(marker, task, step, len(blocks))
        label = taken if isinstance(taken, str) else _first_line(blocks, taken)
        chords.append(Chord(key, f"{verb}_step('{step}')", f"{title}: {label}"))
    if hovered is not None and 1 <= hovered <= len(blocks):
        label = f"Under the mouse: {_first_line(blocks, hovered)}"
        chords.append(Chord("h", f"{verb}_block({hovered})", label))
    else:
        chords.append(Chord("h", NO_HOVERED_ACTION, "Under the mouse: none"))
    return chords
