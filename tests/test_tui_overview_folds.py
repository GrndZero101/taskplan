"""The Projects tab's groups: styled headings with a roll-up, folded and unfolded like milestones."""

from pathlib import Path

import pytest
from rich.text import Text
from textual.widgets import DataTable

from taskplan.tui.app import TpApp
from taskplan.tui.data import Snapshot, load_snapshot
from taskplan.tui.overview import overview_rows
from taskplan.tui.overview_groups import (
    FOLDED,
    HEADING_STYLE,
    OPEN,
    group_above,
    resting_row,
)
from taskplan.tui.projects_screen import ProjectsScreen
from taskplan.tui.sorting import Order, Sort
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)


def _trust_and_work(tp: Runner, tmp_path: Path) -> None:
    """Register api and platform in trust, web in work; api has one done, one open and one of yours."""
    ui_project(tp, tmp_path, "api", "trust")
    tp("--project", "api", "add", "Shipped", "--verify", "pass")
    tp("--project", "api", "add", "Next")
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    assert tp("--project", "api", "start", "T-0001").code == 0
    assert tp("--project", "api", "done", "T-0001").code == 0
    ui_project(tp, tmp_path, "platform", "trust")
    tp("--project", "platform", "add", "Issued", "--verify", "pass")
    assert tp("--project", "platform", "start", "T-0001").code == 0
    assert tp("--project", "platform", "done", "T-0001").code == 0
    ui_project(tp, tmp_path, "web", "work")
    tp("--project", "web", "add", "Deploy")


def _snapshot() -> Snapshot:
    """Return every registered project, loaded."""
    return load_snapshot(frozenset(), env_registry(), WaitReader())


def _app() -> TpApp:
    """Return the app over every registered project, opening on Projects."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)


def _keys(app: TpApp) -> list[str | None]:
    """Return the Projects table's row keys, in order."""
    return [row.value for row in app.screen.query_one("#projects", DataTable).rows]


def _projects(app: TpApp) -> ProjectsScreen:
    """Return the Projects screen, which is on top."""
    screen = app.screen
    assert isinstance(screen, ProjectsScreen)
    return screen


def test_a_heading_is_styled_apart_with_its_fold_glyph(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    rows = overview_rows(_snapshot(), folded=frozenset({"work"}))
    trust, work = rows[0].cells[0], rows[3].cells[0]
    assert isinstance(trust, Text)
    assert isinstance(work, Text)
    assert trust.plain.startswith(OPEN)
    assert work.plain.startswith(FOLDED)
    assert str(trust.style).startswith(HEADING_STYLE)


def test_projects_are_indented_beneath_their_heading(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    rows = overview_rows(_snapshot())
    assert [row.key for row in rows] == ["#trust", "api", "platform", "#work", "web"]
    names = [str(rows[place].cells[0]) for place in (1, 2, 4)]
    assert names == ["  ◆ api", "  ✓ platform", "  ● web"]


def test_a_heading_rolls_up_count_percent_and_yours(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    trust = overview_rows(_snapshot())[0]
    project, done, _, yours = (str(cell) for cell in trust.cells[:4])
    assert project == f"{OPEN}trust · 2 projects"
    assert done == "50%"  # 2 of 4 tasks done across api and platform
    assert yours == "1"


def test_a_folded_group_shows_only_its_heading_with_its_count(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    rows = overview_rows(_snapshot(), folded=frozenset({"trust"}))
    assert [row.key for row in rows] == ["#trust", "#work", "web"]
    assert str(rows[0].cells[0]) == f"{FOLDED}trust · 2 projects"


def test_other_orders_have_no_headings_and_no_folds(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    rows = overview_rows(_snapshot(), Sort(Order.by_name), folded=frozenset({"trust"}))
    assert [row.key for row in rows] == ["api", "platform", "web"]


def test_group_above_and_resting_row() -> None:
    keys = ["#trust", "api", "platform", "#", "web"]
    assert group_above(keys, "platform") == "trust"
    assert group_above(keys, "#trust") == "trust"
    assert group_above(keys, "web") == ""
    assert group_above(keys, None) is None
    assert resting_row(keys, "#") == 3
    assert resting_row(keys, None) == 1
    assert resting_row(["#trust"], None) == 0


@pytest.mark.asyncio
async def test_left_folds_the_cursors_group_and_right_unfolds_it(
    tp: Runner, tmp_path: Path
) -> None:
    _trust_and_work(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _projects(app).cursor_key() == "api"
        await pilot.press("down", "left")
        await pilot.pause()
        assert _keys(app) == ["#trust", "#work", "web"]
        assert _projects(app).cursor_key() == "#trust"
        await pilot.press("right")
        await pilot.pause()
        assert _keys(app) == ["#trust", "api", "platform", "#work", "web"]
        assert _projects(app).cursor_key() == "#trust"


@pytest.mark.asyncio
async def test_folds_survive_a_reload_and_a_trip_to_another_tab(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("left")
        await pilot.pause()
        assert _keys(app) == ["#trust", "#work", "web"]
        await pilot.press("r")
        await pilot.pause()
        assert _keys(app) == ["#trust", "#work", "web"]
        await pilot.press("2")
        await pilot.pause()
        await pilot.press("1")
        await pilot.pause()
        assert _keys(app) == ["#trust", "#work", "web"]


@pytest.mark.asyncio
async def test_find_landing_in_a_folded_group_unfolds_it(tp: Runner, tmp_path: Path) -> None:
    _trust_and_work(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("left")
        await pilot.pause()
        await pilot.press("slash", "p", "l", "a", "t", "enter")
        await pilot.pause()
        assert _projects(app).cursor_key() == "platform"
        await pilot.press("escape")
        await pilot.pause()
        assert _keys(app) == ["#trust", "api", "platform", "#work", "web"]
        assert _projects(app).cursor_key() == "platform"
