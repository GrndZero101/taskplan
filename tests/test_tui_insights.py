"""The insights panel: its figures, its words, and `i` opening it over any tab."""

from pathlib import Path

import pytest

from taskplan.progress import Count
from taskplan.tui.app import TpApp
from taskplan.tui.data import Snapshot, load_snapshot
from taskplan.tui.insights import Bottleneck, FirstItem, GroupFigure, Measure, build_insights
from taskplan.tui.insights_screen import InsightsScreen
from taskplan.tui.insights_text import bottleneck_line, measure_line
from taskplan.tui.mine_screen import MineScreen
from taskplan.tui.sorting import ProjectsShow
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (140, 40)


def _snapshot() -> Snapshot:
    """Return the snapshot of every registered project."""
    return load_snapshot(frozenset(), env_registry(), WaitReader())


def _two_projects(tp: Runner, tmp_path: Path) -> None:
    """Register `beta` (group a), where a task waits on a checkpoint, and `alpha` (group b)."""
    ui_project(tp, tmp_path, "beta", "a")
    ui_project(tp, tmp_path, "alpha", "b")
    assert tp("--project", "beta", "add", "Review", "--kind", "checkpoint").code == 0
    assert tp("--project", "beta", "add", "Ship", "--dep", "C-0001").code == 0
    assert tp("--project", "alpha", "add", "Phase", "--kind", "milestone").code == 0
    tidy = ("--project", "alpha", "add", "Tidy", "--parent", "M-0001", "--verify", "pass")
    assert tp(*tidy).code == 0
    assert tp("--project", "alpha", "start", "T-0001").code == 0
    assert tp("--project", "alpha", "done", "T-0001").code == 0


def test_the_measures_are_done_milestones_tasks_checkpoints_and_what_you_hold(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    insights = build_insights(_snapshot(), ProjectsShow.tracked)
    assert insights.label == "Overall"
    assert insights.measures == [
        Measure("Done", Count(1, 3)),
        Measure("Milestones", Count(0, 1)),
        Measure("Tasks", Count(1, 2)),
        Measure("Checkpoints", Count(0, 1)),
        Measure("You hold", Count(1, 2), "left"),
    ]


def test_the_sections_name_the_bottleneck_what_to_do_first_and_the_groups(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    insights = build_insights(_snapshot(), ProjectsShow.tracked)
    assert insights.bottlenecks == [Bottleneck("beta", 1, 1)]
    assert insights.first == [FirstItem("beta:C-0001", "Review", 1)]
    assert insights.groups == [GroupFigure("a", Count(0, 2)), GroupFigure("b", Count(1, 1))]


def test_a_project_where_nothing_waits_on_you_leaves_those_sections_empty(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path, "alpha")
    assert tp("--project", "alpha", "add", "Tidy").code == 0
    insights = build_insights(_snapshot(), ProjectsShow.tracked)
    assert insights.bottlenecks == []
    assert insights.first == []


def test_showing_only_yours_reads_shown_and_covers_those_projects(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    insights = build_insights(_snapshot(), ProjectsShow.yours)
    assert insights.label == "Shown"
    assert [group.name for group in insights.groups] == ["a"]


def test_a_measure_reads_as_a_long_bar_a_percent_and_done_of_total() -> None:
    line = measure_line(Measure("Tasks", Count(1, 2))).plain
    assert line == f"Tasks        {'█' * 12}{'░' * 12}  50%      1 of 2"
    held = measure_line(Measure("You hold", Count(0, 0), "left")).plain
    assert held == f"You hold     {'░' * 24}    -      0 of 0 left"


def test_a_bottleneck_bar_is_scaled_to_the_most_held() -> None:
    line = bottleneck_line(Bottleneck("keys", 2, 3), most=12).plain
    assert line == f"  {'keys':<18} 2 now · holding 3   ██"


@pytest.mark.asyncio
async def test_i_opens_the_panel_on_any_tab_and_escape_closes_it(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        assert isinstance(app.screen, InsightsScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, InsightsScreen)
        await pilot.press("2", "i")
        await pilot.pause()
        assert isinstance(app.screen, InsightsScreen)
        await pilot.press("i")
        await pilot.pause()
        assert not isinstance(app.screen, InsightsScreen)


@pytest.mark.asyncio
async def test_enter_on_an_item_to_do_first_opens_mine_on_it(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, MineScreen)
        assert screen.cursor_key() == "beta:C-0001"


@pytest.mark.asyncio
async def test_on_a_short_terminal_the_panel_scrolls_and_opens_at_its_bars(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=(80, 16)) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        dialog = app.screen.query_one("#insights-dialog")
        assert dialog.max_scroll_y > 0
        assert dialog.scroll_y == 0
