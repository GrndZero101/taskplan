"""Dragging the line between a `tp ui` tab's list and its detail pane."""

from pathlib import Path

import pytest

from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.divider import Divider
from taskplan.tui.split import MAX_SHARE, MIN_SHARE, share_at
from taskplan.tui.start import MINE
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

WIDE = (120, 30)
NARROW = (80, 30)


def _app() -> TpApp:
    """Return the app over every registered project, its timer off, opening on Mine."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, poll_seconds=0)


def _setup(tp: Runner, tmp_path: Path) -> None:
    """Register `api` with one task of the owner's."""
    ui_project(tp, tmp_path)
    assert tp("--project", "api", "add", "Rotate", "--owner", "human").code == 0


def _pane(app: TpApp) -> DetailPanel:
    """Return the shown tab's detail panel."""
    return app.screen.query_one("#detail", DetailPanel)


def test_share_at_counts_what_lies_past_the_pointer() -> None:
    assert share_at(60, 0, 120) == 50
    assert share_at(84, 0, 120) == 30
    assert share_at(119, 0, 120) == MIN_SHARE
    assert share_at(0, 0, 120) == MAX_SHARE
    assert share_at(5, 0, 0) == MIN_SHARE


@pytest.mark.asyncio
async def test_dragging_the_divider_moves_it(tp: Runner, tmp_path: Path) -> None:
    _setup(tp, tmp_path)
    app = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        divider = app.screen.query_one(Divider)
        start = _pane(app).outer_size.width
        await pilot.mouse_down(divider)
        await pilot.hover(divider, offset=(-30, 0))
        await pilot.mouse_up(divider, offset=(-30, 0))
        await pilot.pause()
        assert app.split.share is not None
        assert _pane(app).outer_size.width > start + 20
        assert not divider.dragging


@pytest.mark.asyncio
async def test_moving_without_a_press_does_nothing(tp: Runner, tmp_path: Path) -> None:
    _setup(tp, tmp_path)
    app = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        divider = app.screen.query_one(Divider)
        await pilot.hover(divider, offset=(-30, 0))
        await pilot.pause()
        assert app.split.share is None


@pytest.mark.asyncio
async def test_the_keys_step_on_from_a_dragged_split(tp: Runner, tmp_path: Path) -> None:
    _setup(tp, tmp_path)
    app = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.pause()
        divider = app.screen.query_one(Divider)
        await pilot.mouse_down(divider)
        await pilot.hover(divider, offset=(-10, 0))
        await pilot.mouse_up(divider, offset=(-10, 0))
        await pilot.pause()
        dragged = app.split.share
        assert dragged is not None
        await pilot.press("greater_than_sign")
        await pilot.pause()
        assert app.split.share == min(MAX_SHARE, dragged + 10)


@pytest.mark.asyncio
async def test_the_divider_hides_while_zoomed(tp: Runner, tmp_path: Path) -> None:
    _setup(tp, tmp_path)
    app = _app()
    async with app.run_test(size=WIDE) as pilot:
        await pilot.press("z")
        await pilot.pause()
        assert not app.screen.query_one(Divider).display
        await pilot.press("z")
        await pilot.pause()
        assert app.screen.query_one(Divider).display


@pytest.mark.asyncio
async def test_stacked_dragging_changes_the_panes_height(tp: Runner, tmp_path: Path) -> None:
    _setup(tp, tmp_path)
    app = _app()
    async with app.run_test(size=NARROW) as pilot:
        await pilot.pause()
        divider = app.screen.query_one(Divider)
        assert divider.outer_size.height == 1
        start = _pane(app).outer_size.height
        await pilot.mouse_down(divider)
        await pilot.hover(divider, offset=(0, -5))
        await pilot.mouse_up(divider, offset=(0, -5))
        await pilot.pause()
        assert _pane(app).outer_size.height > start
        assert _pane(app).outer_size.width == NARROW[0]
