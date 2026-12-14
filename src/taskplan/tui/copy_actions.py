"""Copying from `tp ui`: the selected task's id, its work command, or a block of its runbook.

Each function takes the app, to copy and say with, and the task under the cursor, which
`TpApp`'s copy keys (the `c` menu, which `y` opens too, and `Y`) have already found. Each copy
ends with a one-line note (`detail_view.copy_note`); copying a block moves the current-block
marker (`block_marker.BlockMarker`) to it, so `c j` goes on from there.
"""

from .detail_view import NO_COMMAND, copy_note, selected_command
from .nav_app import NavApp
from .runbook import runbook_of
from .selection import Selected, qualified_id


def copy_id(app: NavApp, current: Selected) -> None:
    """Copy the selected task's qualified id.

    Args:
        app: The app, to copy and say with.
        current: The task under the cursor.
    """
    qualified = qualified_id(current)
    app.copy_to_clipboard(qualified)
    app.say(copy_note(qualified, None))


def copy_command(app: NavApp, current: Selected) -> None:
    """Copy the selected task's work command, or say it has none.

    Args:
        app: The app, to copy and say with.
        current: The task under the cursor.
    """
    command = selected_command(current)
    if command is None:
        app.say(NO_COMMAND, "warning")
        return
    app.copy_to_clipboard(command)
    app.say(copy_note(command, None))


def copy_block(app: NavApp, current: Selected, number: int) -> None:
    """Copy code block `number` of the selected task's runbook, exactly as written.

    Args:
        app: The app, to copy and say with.
        current: The task under the cursor.
        number: The block's number, from 1, as the detail panel shows it.
    """
    blocks = runbook_of(current.task).blocks
    if not 1 <= number <= len(blocks):
        app.say(f"no code block {number} here", "warning")
        return
    text = blocks[number - 1]
    app.copy_to_clipboard(text)
    app.move_marker(qualified_id(current), number)
    app.say(copy_note(f"block {number} of {len(blocks)}", text))
