"""Copying a runbook's blocks: the menus' `j`, `k`, `c` and `h`, and the bar over each block."""

from pathlib import Path

import pytest
from textual.selection import Selection
from textual.widgets import Static
from textual.widgets.markdown import MarkdownFence

from taskplan.tui.app import TpApp
from taskplan.tui.block_marker import NO_HOVERED_ACTION, BlockMarker, Step, step_block, step_chords
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.runbook_markdown import CURRENT_CLASS
from taskplan.tui.start import MINE
from taskplan.tui.tabs import TabBar
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project
from tests.test_tui_shell_pane import TMUX, FakeTmux, PaneStarter

SIZE = (120, 40)
RUNBOOK = (
    "### Steps\n\n1. Log in:\n\n   ```bash\n   ssh nas\n   ```\n\n"
    "2. Restart:\n\n   ```bash\n   systemctl restart api\n   curl -f localhost\n   ```\n\n"
    "3. Check:\n\n   ```bash\n   journalctl -u api\n   ```\n"
)
BLOCKS = ["ssh nas", "systemctl restart api\ncurl -f localhost", "journalctl -u api"]


# The marker's steps, with no app


def test_next_starts_at_block_1_and_stops_at_the_last() -> None:
    fresh = BlockMarker()
    assert step_block(fresh, "p:T-0001", Step.next, 3) == 1
    assert step_block(BlockMarker("p:T-0001", 2), "p:T-0001", Step.next, 3) == 3
    last = step_block(BlockMarker("p:T-0001", 3), "p:T-0001", Step.next, 3)
    assert isinstance(last, str)
    assert "block 3 is the last" in last


def test_previous_stops_at_block_1() -> None:
    assert step_block(BlockMarker("p:T-0001", 3), "p:T-0001", Step.previous, 3) == 2
    first = step_block(BlockMarker("p:T-0001", 1), "p:T-0001", Step.previous, 3)
    assert isinstance(first, str)
    assert "block 1 is the first" in first


def test_current_is_block_1_before_any_copy() -> None:
    assert step_block(BlockMarker(), "p:T-0001", Step.current, 3) == 1
    assert step_block(BlockMarker("p:T-0001", 2), "p:T-0001", Step.current, 3) == 2


def test_another_task_starts_again_before_block_1() -> None:
    marker = BlockMarker("p:T-0001", 2)
    assert step_block(marker, "p:T-0002", Step.next, 3) == 1
    assert step_block(marker, "p:T-0002", Step.current, 3) == 1


def test_a_runbook_with_fewer_blocks_than_the_marker_counts_from_its_last() -> None:
    assert step_block(BlockMarker("p:T-0001", 5), "p:T-0001", Step.previous, 2) == 1


def test_no_blocks_says_so() -> None:
    refused = step_block(BlockMarker(), "p:T-0001", Step.next, 0)
    assert isinstance(refused, str)


def test_step_chords_name_the_block_each_key_takes() -> None:
    chords = step_chords("copy", BlockMarker("p:T-0001", 1), "p:T-0001", BLOCKS, hovered=3)
    by_key = {chord.key: chord for chord in chords}
    assert list(by_key) == ["j", "k", "c", "h"]
    assert by_key["j"].action == "copy_step('next')"
    assert by_key["j"].help == "Next: block 2: systemctl restart api"
    assert "block 1 is the first" in by_key["k"].help
    assert by_key["c"].help == "Current: block 1: ssh nas"
    assert by_key["h"].action == "copy_block(3)"


def test_h_with_nothing_under_the_mouse_says_so() -> None:
    chords = step_chords("send", BlockMarker(), "p:T-0001", BLOCKS, hovered=None)
    assert chords[-1].action == NO_HOVERED_ACTION


# Through the app


def _app(environ: dict[str, str] | None = None, tmux: FakeTmux | None = None) -> TpApp:
    """Return the app over every registered project, on Mine, its timer off."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    if tmux is None:
        return TpApp(snapshot, registry, start=MINE, poll_seconds=0, environ=environ or {})
    return TpApp(
        snapshot,
        registry,
        start=MINE,
        poll_seconds=0,
        environ=environ or {},
        starter=PaneStarter(),
        tmux=tmux,
    )


def _add(tp: Runner, title: str = "Rotate") -> None:
    """Add a task of the owner's, with the three-block runbook, to `api`."""
    assert tp("--project", "api", "add", title, "--owner", "human", "--desc", RUNBOOK).code == 0


@pytest.mark.asyncio
async def test_c_j_walks_the_blocks_in_order_and_c_k_goes_back(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        copied: list[str] = []
        for _ in range(3):
            await pilot.press("c", "j")
            await pilot.pause()
            copied.append(app.clipboard)
        assert copied == BLOCKS
        await pilot.press("c", "j")
        await pilot.pause()
        assert app.clipboard == BLOCKS[2]
        assert "block 3 is the last" in app.notes[-1].message
        await pilot.press("c", "k")
        await pilot.pause()
        assert app.clipboard == BLOCKS[1]
        await pilot.press("c", "c")
        await pilot.pause()
        assert app.clipboard == BLOCKS[1]
        assert "block 2 of 3" in app.notes[-1].message


@pytest.mark.asyncio
async def test_a_numbered_copy_moves_the_marker(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("c", "2")
        await pilot.pause()
        await pilot.press("c", "j")
        await pilot.pause()
        assert app.clipboard == BLOCKS[2]


@pytest.mark.asyncio
async def test_another_task_starts_again_at_block_1(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp, "First")
    _add(tp, "Second")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("c", "3")
        await pilot.pause()
        await pilot.press("j")
        await pilot.pause()
        await pilot.press("c", "j")
        await pilot.pause()
        assert app.clipboard == BLOCKS[0]


def _fences(app: TpApp) -> list[MarkdownFence]:
    """Return the code blocks the shown detail panel draws."""
    return list(app.screen.query_one("#detail", DetailPanel).markdown.query(MarkdownFence))


@pytest.mark.asyncio
async def test_c_h_copies_the_whole_block_under_the_mouse(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.hover(_fences(app)[1])
        await pilot.press("c", "h")
        await pilot.pause()
        assert app.clipboard == BLOCKS[1]
        await pilot.press("c", "j")
        await pilot.pause()
        assert app.clipboard == BLOCKS[2]


@pytest.mark.asyncio
async def test_c_h_copies_the_whole_block_holding_the_selection(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        label = _fences(app)[2].query_one("Label")
        app.screen.selections = {label: Selection(None, None)}
        await pilot.press("c", "h")
        await pilot.pause()
        assert app.clipboard == BLOCKS[2]


@pytest.mark.asyncio
async def test_c_h_with_no_block_under_the_mouse_says_so(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.hover("#queue")
        await pilot.press("c", "h")
        await pilot.pause()
        assert app.clipboard == ""
        assert "no code block under the mouse" in app.notes[-1].message


@pytest.mark.asyncio
async def test_s_j_sends_the_next_block_and_shares_the_marker(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    tmux = FakeTmux({"%7"})
    app = _app(TMUX, tmux)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        await pilot.press("c", "j")
        await pilot.pause()
        await pilot.press("s", "j")
        await pilot.pause()
    loads = [stdin for argv, stdin in tmux.calls if argv[1] == "load-buffer"]
    assert loads == [BLOCKS[1]]
    assert app.block_marker == BlockMarker("api:T-0001", 2)


# The bar over each code block


def _bar(fence: MarkdownFence) -> tuple[str, str]:
    """Return a code block bar's title and buttons, as plain text."""
    title = str(fence.query_one(".block-title", Static).render())
    buttons = str(fence.query_one(".block-buttons", Static).render())
    return title, buttons


@pytest.mark.asyncio
async def test_each_block_wears_a_bar_naming_its_number_and_language(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        bars = [_bar(fence) for fence in _fences(app)]
        assert [title for title, _ in bars] == ["[1] bash", "[2] bash", "[3] bash"]
        assert all(buttons == "⧉ copy" for _, buttons in bars)


@pytest.mark.asyncio
async def test_inside_tmux_the_bar_offers_send_too(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app(TMUX, FakeTmux(set()))
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _bar(_fences(app)[0])[1] == "⧉ copy  ▶ send"


@pytest.mark.asyncio
async def test_clicking_copy_copies_the_whole_block(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        buttons = _fences(app)[1].query_one(".block-buttons", Static)
        await pilot.click(buttons, offset=(1, 0))
        await pilot.pause()
        assert app.clipboard == BLOCKS[1]
        assert app.block_marker == BlockMarker("api:T-0001", 2)


@pytest.mark.asyncio
async def test_the_current_blocks_bar_is_highlighted(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert not any(fence.has_class(CURRENT_CLASS) for fence in _fences(app))
        await pilot.press("c", "j")
        await pilot.pause()
        await pilot.press("c", "j")
        await pilot.pause()
        current = [fence.has_class(CURRENT_CLASS) for fence in _fences(app)]
        assert current == [False, True, False]


@pytest.mark.asyncio
async def test_a_block_that_lost_its_bar_does_not_stop_a_copy(tp: Runner, tmp_path: Path) -> None:
    """While Markdown replaces a runbook, a block on screen can have no bar; copying goes on."""
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await _fences(app)[0].query_one(".block-header").remove()
        app.move_marker("api:T-0001", 1)
        await pilot.press("c", "c")
        await pilot.pause()
        assert app.clipboard == BLOCKS[0]
        assert app.is_running


# Scrolling the current block into view

LONG_STEPS = 12
TALL_LINES = 40


def _long_runbook() -> str:
    """Return a runbook of LONG_STEPS short blocks, with prose between, then one tall block."""
    parts = ["### Steps\n"]
    for number in range(1, LONG_STEPS + 1):
        parts.append(
            f"{number}. Step {number}, which needs some words.\n\n   ```bash\n   echo {number}\n   ```\n"
        )
    tall = "\n".join(f"line {line}" for line in range(TALL_LINES))
    parts.append(f"Then the long one:\n\n```text\n{tall}\n```\n")
    return "\n".join(parts)


def _on_screen(app: TpApp, number: int) -> tuple[bool, bool]:
    """Return whether block `number`'s top is in the pane's window, and whether all of it is."""
    panel = app.screen.query_one("#detail", DetailPanel)
    window = panel.scroller.region
    block = _fences(app)[number - 1].region
    top_shown = window.y <= block.y < window.bottom
    return top_shown, top_shown and block.bottom <= window.bottom


@pytest.mark.asyncio
async def test_stepping_scrolls_each_block_into_view(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    desc = _long_runbook()
    assert tp("--project", "api", "add", "Long", "--owner", "human", "--desc", desc).code == 0
    app = _app()
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        for number in range(1, LONG_STEPS + 1):
            await pilot.press("c", "j")
            await pilot.pause()
            assert _on_screen(app, number) == (True, True), number
            assert _fences(app)[number - 1].has_class(CURRENT_CLASS), number
        await pilot.press("c", "j")
        await pilot.pause()
        assert _on_screen(app, LONG_STEPS + 1)[0]
        await pilot.press("c", "1")
        await pilot.pause()
        assert _on_screen(app, 1) == (True, True)


@pytest.mark.asyncio
async def test_a_click_on_a_tab_name_shows_that_tab(tp: Runner, tmp_path: Path) -> None:
    """A newcomer clicks the Projects pill in the tab bar instead of pressing 1."""
    ui_project(tp, tmp_path)
    _add(tp)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        bar = app.screen.query_one(TabBar)
        line = str(bar.render())
        await pilot.click(TabBar, offset=(line.index("Projects") + 2, 0))
        await pilot.pause()
        assert type(app.screen).__name__ == "ProjectsScreen"
        line = str(app.screen.query_one(TabBar).render())
        await pilot.click(TabBar, offset=(line.index("Mine") + 2, 0))
        await pilot.pause()
        assert type(app.screen).__name__ == "MineScreen"
