"""The action row against the keys: every act key, pressed on a task, says exactly its `Offer`.

An offered key never warns; a refused one warns with the very sentence its `Offer.refusal` holds.
"""

from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.screen import ModalScreen

from taskplan import actions
from taskplan.launching import Launch
from taskplan.options import Runtime
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_view import Offer, selected_offers
from taskplan.tui.list_screen import ListScreen
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
# tmux, so a terminal or claude starts in a new window rather than suspending the app.
ENVIRON = {"TMUX": "tmux-socket,1,0", "SHELL": "/bin/zsh", "COMSPEC": "C:\\Windows\\cmd.exe"}


def _no_run(rt: Runtime, request: actions.Request) -> None:
    """Stand in for `actions.run`: change no store."""
    del rt, request


def _no_start(launch: Launch, cwd: Path) -> None:
    """Stand in for `launching.start`: start nothing."""
    del launch, cwd


def _estate(tp: Runner, tmp_path: Path) -> None:
    """Register api: a milestone, the owner's tasks, an agent's, a checkpoint, a question, a link."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--parent", "M-0001")
    tp("--project", "api", "add", "Build", "--desc", "See https://docs.example/run")
    tp("--project", "api", "add", "Review", "--kind", "checkpoint")
    tp("--project", "api", "add", "Decide", "--owner", "human")
    tp("--project", "api", "ask", "T-0004", "Which vendor?")
    tp("--project", "api", "add", "Old", "--owner", "human")
    tp("--project", "api", "block", "T-0005", "--reason", "waiting on legal")


async def _settle(app: TpApp, pilot: Pilot) -> None:
    """Close any dialog the key opened, and wait for any action it ran."""
    await app.workers.wait_for_complete()
    await pilot.pause()
    while isinstance(app.screen, ModalScreen):
        await pilot.press("escape")
        await pilot.pause()


async def _check_row(app: TpApp, pilot: Pilot) -> list[Offer]:
    """Press every act key on the cursor's task; return the offers it was checked against."""
    current = app.selected()
    assert current is not None
    found = selected_offers(current)
    for offer in found:
        before = len(app.notes)
        await pilot.press(offer.key)
        await pilot.pause()
        warned = [note.message for note in app.notes[before:] if note.severity != "information"]
        expected = [] if offer.refusal is None else [offer.refusal]
        assert warned == expected, (current.task.id, offer)
        await _settle(app, pilot)
    return found


@pytest.mark.asyncio
async def test_every_act_key_says_what_its_offer_says(tp: Runner, tmp_path: Path) -> None:
    _estate(tp, tmp_path)
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    app = TpApp(snapshot, registry, environ=ENVIRON, starter=_no_start, runner=_no_run)
    refused: set[str] = set()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "v", "a")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ListScreen)
        table = screen.table()
        for row in range(table.row_count):
            table.move_cursor(row=row)
            await pilot.pause()
            if app.selected() is None:
                continue
            found = await _check_row(app, pilot)
            refused.update(offer.key for offer in found if offer.refusal is not None)
    assert {"a", "d", "n", "u", "f", "x", "o", "Y"} <= refused
