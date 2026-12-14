"""Getting around `tp ui` through Pilot: the footer as drawn, Home and End, keys used on the
wrong tab, and the help dialog at 80 by 24."""

from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable, Static

from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.keymap import ChordMenu, HelpScreen
from taskplan.tui.list_screen import ListScreen
from taskplan.tui.start import MINE
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
SMALL = (80, 24)


def _app() -> TpApp:
    """Return the app over every registered project, opening on Mine."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry, start=MINE)


def _drawn(app: TpApp) -> list[str]:
    """Return the footer's entries as drawn on the tab in front: `KEY DESCRIPTION` each."""
    entries: list[str] = []
    for key in app.screen.query("FooterKey"):
        entries.append(" ".join(str(key.render()).split()))
    return entries


def _cursor(app: TpApp) -> str | None:
    """Return the row key under the cursor of the tab in front."""
    screen = app.screen
    assert isinstance(screen, ListScreen)
    return screen.cursor_key()


def _two_rows(tp: Runner, tmp_path: Path) -> None:
    """Register api, with an agent's task and then one of the owner's."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Rotate", "--owner", "human")


async def _footers(app: TpApp, pilot: Pilot) -> dict[str, list[str]]:
    """Visit Mine, a project (Enter), Unlock (U), Decisions (5) and Projects (1); return each drawn footer."""
    found: dict[str, list[str]] = {}
    await pilot.pause()
    found["mine"] = _drawn(app)
    await pilot.press("enter")
    await pilot.pause()
    found["project"] = _drawn(app)
    await pilot.press("U")
    await pilot.pause()
    found["unlock"] = _drawn(app)
    await pilot.press("5")
    await pilot.pause()
    found["decisions"] = _drawn(app)
    await pilot.press("1")
    await pilot.pause()
    found["projects"] = _drawn(app)
    return found


@pytest.mark.asyncio
async def test_footer_draws_move_and_open_on_each_tab(tp: Runner, tmp_path: Path) -> None:
    _two_rows(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        found = await _footers(app, pilot)
    common = {"1-5 Tabs", "↑↓ Move", "/ Find", "? All keys", "q Quit", "^p Command palette"}
    assert set(found["projects"]) == common | {", Sort", "v Show", "Enter Open", "w Waiting"}
    assert set(found["mine"]) == common | {"v Show", "Enter Open"}
    assert set(found["project"]) == common | {"←→ Fold", "v Show"}
    assert set(found["unlock"]) == common | {"Enter Open"}
    assert set(found["decisions"]) == common | {"Enter Open"}
    for tab, entries in found.items():
        assert len(entries) <= 10, (tab, entries)


@pytest.mark.asyncio
async def test_home_and_end_go_to_the_first_and_last_row(tp: Runner, tmp_path: Path) -> None:
    _two_rows(tp, tmp_path)
    ui_project(tp, tmp_path, "ops")
    ui_project(tp, tmp_path, "web")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("v", "a")
        await pilot.pause()
        assert _cursor(app) == "api:T-0002"
        await pilot.press("end")
        await pilot.pause()
        assert _cursor(app) == "api:T-0001"
        await pilot.press("home")
        await pilot.pause()
        assert _cursor(app) == "api:T-0002"
        await pilot.press("1")
        await pilot.pause()
        assert _cursor(app) == "api"
        await pilot.press("end")
        await pilot.pause()
        assert _cursor(app) == "web"
        await pilot.press("home")
        await pilot.pause()
        assert _cursor(app) == "#"  # a group's heading holds the cursor on Projects


@pytest.mark.asyncio
async def test_a_key_for_another_tab_says_where_it_belongs(tp: Runner, tmp_path: Path) -> None:
    _two_rows(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("comma")
        await pilot.pause()
        assert not isinstance(app.screen, ChordMenu)
        assert app.notes[-1].message == ", sort: on the Projects tab only"
        await pilot.press("w")
        await pilot.pause()
        assert (
            app.notes[-1].message
            == "w go to the task that frees the most: on the Projects tab only"
        )
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_mode == "project"
        await pilot.press("enter")
        await pilot.pause()
        assert (
            app.notes[-1].message
            == "Enter open project: on the Projects, Mine, Unlock and Decisions tabs only"
        )
        await pilot.press("U")
        await pilot.pause()
        assert app.current_mode == "unlock"
        await pilot.press("v")
        await pilot.pause()
        assert not isinstance(app.screen, ChordMenu)
        assert app.notes[-1].message == "v show: on the Projects, Mine and Project tabs only"
        assert all(note.severity == "warning" for note in app.notes)


@pytest.mark.asyncio
async def test_t_on_an_empty_project_tab_says_none_is_open(tp: Runner, tmp_path: Path) -> None:
    _two_rows(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("3")
        await pilot.pause()
        await pilot.press("T")
        await pilot.pause()
        assert (
            app.notes[-1].message == "no project is open here yet; Enter on a project opens it here"
        )


@pytest.mark.asyncio
async def test_help_fits_80_by_24(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SMALL) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, HelpScreen)
        hint = screen.query_one(".hint", Static)
        assert hint.region.y >= 0
        assert hint.region.bottom <= SMALL[1]
        assert hint.region.height == 1
        table = screen.query_one("#help-keys", DataTable)
        assert table.virtual_size.width <= table.scrollable_content_region.width
