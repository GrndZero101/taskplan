"""Sending a runbook code block from `tp ui` to the tmux shell pane `t` opened beside it.

The flow: `s` opens the send menu (`TpApp.action_send_menu`, its chords from `send_chords`: the
marker's steps `j`, `k`, `c` and `h` from `block_marker.step_chords`, then a digit per block), and
each runs `send_block`, which moves the current-block marker to the block it sent. That refuses off tmux, naming `y` as the way to copy instead, and
when the project has no live pane (`tmux.pane_alive`), naming `t`; otherwise it pastes the block
as written (`tmux.paste_into`), never pressing Enter, so the owner reads it before running it.
"""

from ..tmux import pane_alive, paste_into
from .detail_view import copy_note
from .keys import Chord
from .nav_app import NavApp
from .runbook import Runbook, runbook_of
from .selection import Selected, qualified_id

SEND_KEYS = 9  # blocks the menu offers a digit for


def send_chords(runbook: Runbook, steps: list[Chord]) -> list[Chord]:
    """Return the send menu: the marker's steps, then a digit per code block, up to nine.

    Args:
        runbook: The task's numbered runbook.
        steps: The `j`, `k`, `c` and `h` keys, from `block_marker.step_chords`.

    Returns:
        `steps`, then `1`-`9` labelled with each block's first line; nothing without blocks.
    """
    if not runbook.blocks:
        return []
    chords: list[Chord] = list(steps)
    for number, block in enumerate(runbook.blocks[:SEND_KEYS], start=1):
        first = block.split("\n")[0]
        chords.append(Chord(str(number), f"send_block({number})", first[:40]))
    return chords


def send_block(app: NavApp, current: Selected, number: int) -> None:
    """Paste code block `number` of the selected task's runbook into its project's shell pane.

    Args:
        app: The app, for its environment, its panes, its tmux runner and to say with.
        current: The task under the cursor.
        number: The block's number, from 1, as the detail panel shows it.
    """
    if "TMUX" not in app.environ:
        app.say(
            f"s sends to a tmux pane, and tp ui is not in tmux; c {number} copies it", "warning"
        )
        return
    blocks = runbook_of(current.task).blocks
    if not 1 <= number <= len(blocks):
        app.say(f"no code block {number} here", "warning")
        return
    project = current.project
    pane = app.shell_panes.get(project)
    if pane is None or not pane_alive(pane, app.tmux):
        app.shell_panes.pop(project, None)
        app.say(f"no shell pane open for {project}; t opens one beside tp ui", "warning")
        return
    text = blocks[number - 1]
    if not paste_into(pane, text, app.tmux):
        app.say(f"tmux could not paste into pane {pane}; c {number} copies it instead", "error")
        return
    app.move_marker(qualified_id(current), number)
    app.say(copy_note(f"sent block {number} to pane {pane}", text) + " · Enter there runs it")
