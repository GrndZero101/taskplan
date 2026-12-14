"""The `tp ui` detail pane: long lines wrap inside it, and the owner can make it wider."""

from pathlib import Path

import pytest
from textual.color import Color
from textual.widget import Widget
from textual.widgets.markdown import MarkdownFence

from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.split import MAX_SHARE
from taskplan.tui.start import MINE
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 40)
MIN_BRIGHTNESS_GAP = 0.03
URL = (
    "https://github.com/GrndZero101/taskplan/blob/main/docs/a-very-long-path/that-goes-on-and-on.md"
)
INSTALL = (
    'uv tool install --reinstall --refresh "taskplan[tui] @ '
    'git+https://github.com/GrndZero101/taskplan@main" --with-some-flag --and-another-one'
)
RUNBOOK = (
    f"### Steps\n\n1. Read {URL} first.\n\n2. Install:\n\n   ```powershell\n   {INSTALL}\n   ```\n"
)


def _app() -> TpApp:
    """Return the app over every registered project, its timer off, opening on Mine."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, poll_seconds=0)


def _panel(app: TpApp) -> DetailPanel:
    """Return the shown tab's detail panel."""
    return app.screen.query_one("#detail", DetailPanel)


def _add(tp: Runner) -> None:
    """Add a task of the owner's, with a runbook, to `api`."""
    assert tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK).code == 0


def _too_wide(panel: DetailPanel) -> list[str]:
    """Return each scrolling part of the panel's runbook whose content is wider than it shows."""
    wide: list[str] = []
    for child in [panel.scroller, *panel.markdown.walk_children(Widget)]:
        if child.is_scrollable and child.virtual_size.width > child.size.width:
            wide.append(f"{type(child).__name__} {child.virtual_size.width}>{child.size.width}")
    return wide


@pytest.mark.asyncio
async def test_long_code_and_links_wrap_inside_the_pane(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    assert tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK).code == 0
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.pause(0.2)
        panel = _panel(app)
        assert _too_wide(panel) == []


@pytest.mark.parametrize("theme", ["textual-dark", "textual-light"])
@pytest.mark.asyncio
async def test_a_code_block_stands_out_in_the_theme(tp: Runner, tmp_path: Path, theme: str) -> None:
    """A code block's background is set apart from the pane's, and its text is the theme's."""
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        app.theme = theme
        await pilot.pause(0.2)
        fence = _panel(app).query_one(MarkdownFence)
        pane, block = fence.background_colors
        gap = abs(pane.brightness - block.brightness)
        assert gap > MIN_BRIGHTNESS_GAP, f"{pane.hex} vs {block.hex}"
        assert fence.styles.border_left[0] == "outer"
        foreground = Color.parse(app.get_css_variables()["foreground"])
        assert fence.styles.color == foreground


@pytest.mark.asyncio
async def test_a_wrapped_block_still_copies_as_written(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    assert tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK).code == 0
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("y", "1")
        await pilot.pause()
        assert app.clipboard == INSTALL


# Widening, narrowing and zooming the pane


def _pane_width(app: TpApp) -> int:
    """Return the detail pane's width now, in cells."""
    return _panel(app).outer_size.width


@pytest.mark.asyncio
async def test_greater_and_less_than_resize_the_pane(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        start = _pane_width(app)
        await pilot.press("greater_than_sign")
        await pilot.pause()
        wider = _pane_width(app)
        assert wider > start
        await pilot.press("less_than_sign", "less_than_sign")
        await pilot.pause()
        assert _pane_width(app) < start


@pytest.mark.asyncio
async def test_the_pane_stops_at_its_bounds_and_says_so(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press(*["greater_than_sign"] * 8)
        await pilot.pause()
        assert app.split.share == MAX_SHARE
        assert any("as wide as it goes" in note.message for note in app.notes)
        assert _pane_width(app) < SIZE[0]


@pytest.mark.asyncio
async def test_z_zooms_the_pane_and_back(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        start = _pane_width(app)
        await pilot.press("z")
        await pilot.pause()
        assert _pane_width(app) == SIZE[0]
        assert not app.screen.query_one("#queue").display
        await pilot.press("z")
        await pilot.pause()
        assert _pane_width(app) == start
        assert app.screen.query_one("#queue").display


@pytest.mark.asyncio
async def test_the_split_holds_across_tabs_and_reloads(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("greater_than_sign", "greater_than_sign")
        await pilot.pause()
        share = app.split.share
        assert share is not None
        await pilot.press("1")
        await pilot.pause()
        pane = app.screen.query_one("#projects-detail", DetailPanel)
        assert pane.outer_size.width == pytest.approx(SIZE[0] * share / 100, abs=2)
        await pilot.press("2")
        await pilot.pause()
        app.action_reload()
        await pilot.pause()
        assert _pane_width(app) == pytest.approx(SIZE[0] * share / 100, abs=2)


@pytest.mark.asyncio
async def test_stacked_the_keys_change_the_panes_height(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        start = _panel(app).outer_size.height
        await pilot.press("greater_than_sign")
        await pilot.pause()
        assert _panel(app).outer_size.height > start
        assert _panel(app).outer_size.width == 80
