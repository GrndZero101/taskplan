"""The runbook block keys of `tp ui`'s copy and send menus: `j`, `k`, `c` and `h`.

The flow: opening the `c` (or `y`) menu or the `s` menu asks `menu_steps` for its step keys, which
reads the app's current-block marker and the block under the mouse or the selection
(`hovered_block`, read before the menu covers the panel), and builds them with
`block_marker.step_chords`. A step key runs `copy_step` or `send_step`, which turn the step into a
block number (`block_marker.step_block`) and hand it to `copy_actions.copy_block` or
`send_actions.send_block`; those move the marker.
"""

from .block_marker import Step, step_block, step_chords
from .copy_actions import copy_block
from .detail_panel import block_under
from .keys import Chord
from .nav_app import NavApp
from .runbook import runbook_of
from .selection import Selected, qualified_id
from .send_actions import send_block


def hovered_block(app: NavApp) -> int | None:
    """Return the runbook block holding the mouse selection, else the one under the mouse.

    Args:
        app: The running app, whose screen holds the selection and the mouse.

    Returns:
        The block's number, from 1, or None when neither is in a code block.
    """
    selected = list(app.screen.selections)
    return block_under([*selected, app.mouse_over])


def menu_steps(app: NavApp, current: Selected, verb: str) -> list[Chord]:
    """Return the `j`, `k`, `c` and `h` keys of a menu on `current`'s runbook.

    Args:
        app: The app, for its marker and the mouse.
        current: The task under the cursor.
        verb: `copy` or `send`, the menu's action.

    Returns:
        The step chords, each labelled with the block it would take.
    """
    blocks = runbook_of(current.task).blocks
    task = qualified_id(current)
    return step_chords(verb, app.block_marker, task, blocks, hovered_block(app))


def _stepped(app: NavApp, current: Selected, step: str) -> int | None:
    """Return the block `step` takes on `current`, or say why there is none and return None."""
    count = len(runbook_of(current.task).blocks)
    taken = step_block(app.block_marker, qualified_id(current), Step(step), count)
    if isinstance(taken, str):
        app.say(taken, "warning")
        return None
    return taken


def copy_step(app: NavApp, current: Selected, step: str) -> None:
    """Copy the block `step` takes from the marker: the next, the previous, or the current one.

    Args:
        app: The app, to copy and say with.
        current: The task under the cursor.
        step: A `block_marker.Step` value.
    """
    number = _stepped(app, current, step)
    if number is not None:
        copy_block(app, current, number)


def send_step(app: NavApp, current: Selected, step: str) -> None:
    """Send the block `step` takes from the marker to the shell pane.

    Args:
        app: The app, for its panes and to say with.
        current: The task under the cursor.
        step: A `block_marker.Step` value.
    """
    number = _stepped(app, current, step)
    if number is not None:
        send_block(app, current, number)
