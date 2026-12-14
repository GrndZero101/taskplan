"""Where each project stands on the Projects tab: one state, its glyph, its colour, and the legend."""

from pathlib import Path

import pytest
from rich.text import Text
from textual.widgets import Static

from taskplan.progress import Count, Progress
from taskplan.tui.app import TpApp
from taskplan.tui.data import Snapshot, load_snapshot
from taskplan.tui.keymap import HelpScreen
from taskplan.tui.overview import overview_rows
from taskplan.tui.sorting import Figures, Order, Sort
from taskplan.tui.standing import (
    DEFAULT_STANDING_PALETTE,
    GLYPHS,
    ORDER,
    Standing,
    legend,
    palette_from,
    standing_of,
    worst,
)
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
PALETTE = DEFAULT_STANDING_PALETTE


def _progress(left: int) -> Progress:
    """Return a project's progress with `left` tasks still open, out of four."""
    done = 4 - left
    percent = done * 100 // 4
    return Progress(done, 4, left, percent, 0, Count(0, 0), None)


def _figures(*, yours: int = 0, agents: int = 0, blocked: int = 0) -> Figures:
    """Return the counts of a project named api."""
    return Figures("api", None, yours, agents, blocked)


def test_each_state_is_found_from_the_counts() -> None:
    assert standing_of(_figures(blocked=1), _progress(1)) is Standing.stuck
    assert standing_of(_figures(yours=1), _progress(1)) is Standing.yours
    assert standing_of(_figures(agents=1), _progress(1)) is Standing.moving
    assert standing_of(_figures(), _progress(0)) is Standing.done


def test_work_for_the_owner_reads_yours_whatever_is_blocked() -> None:
    every = _figures(yours=1, agents=1, blocked=1)
    assert standing_of(every, _progress(3)) is Standing.yours
    assert standing_of(_figures(yours=1, blocked=5), _progress(3)) is Standing.yours


def test_work_for_an_agent_reads_moving_whatever_is_blocked() -> None:
    assert standing_of(_figures(agents=25, blocked=6), _progress(4)) is Standing.moving


def test_work_left_that_no_one_can_take_is_stuck() -> None:
    assert standing_of(_figures(), _progress(2)) is Standing.stuck
    assert standing_of(_figures(blocked=2), _progress(2)) is Standing.stuck


def test_each_state_has_its_own_colour_and_glyph() -> None:
    styles = {PALETTE.style(standing) for standing in ORDER}
    assert [PALETTE.style(standing) for standing in ORDER] == ["red", "yellow", "green", "dim"]
    assert len(styles) == len(ORDER)
    assert len(set(GLYPHS.values())) == len(ORDER)


def test_the_theme_gives_the_colours_and_done_stays_dim() -> None:
    theme = {"text-error": "#D17E92", "text-warning": "#FFC473", "text-success": "#8AD4A1"}
    palette = palette_from(theme)
    assert (palette.stuck, palette.yours, palette.moving) == ("#D17E92", "#FFC473", "#8AD4A1")
    assert palette.done == "dim"
    assert palette_from({"text-error": "auto 60%"}).stuck == "red"


def test_worst_is_the_first_in_order() -> None:
    assert worst([Standing.done, Standing.yours, Standing.moving]) is Standing.yours
    assert worst([]) is None


def _four(tp: Runner, tmp_path: Path) -> Snapshot:
    """Register one project in each state, all in group g; return them loaded."""
    ui_project(tp, tmp_path, "held", "g")
    tp("--project", "held", "add", "Wait")
    tp("--project", "held", "block", "T-0001", "--reason", "vendor")
    ui_project(tp, tmp_path, "mine", "g")
    tp("--project", "mine", "add", "Sign", "--owner", "human")
    ui_project(tp, tmp_path, "busy", "g")
    tp("--project", "busy", "add", "Build")
    ui_project(tp, tmp_path, "calm", "g")
    return load_snapshot(frozenset(), env_registry(), WaitReader())


def test_blocked_and_held_still_count_on_a_moving_project(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api")
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Wait")
    tp("--project", "api", "block", "T-0002", "--reason", "vendor")
    snapshot = load_snapshot(frozenset(), env_registry(), WaitReader())
    row = overview_rows(snapshot, Sort(Order.by_name))[0]
    assert str(row.cells[0]) == f"{GLYPHS[Standing.moving]} api"
    assert row.cells[4:6] == ("1", "1")  # one for an agent, one blocked


def _name_cell(snapshot: Snapshot, name: str) -> Text:
    """Return project `name`'s name cell under the by-name order."""
    for row in overview_rows(snapshot, Sort(Order.by_name)):
        if row.key == name:
            cell = row.cells[0]
            assert isinstance(cell, Text)
            return cell
    raise AssertionError(name)


def test_each_project_row_shows_its_state_in_glyph_and_colour(tp: Runner, tmp_path: Path) -> None:
    snapshot = _four(tp, tmp_path)
    for name, standing in (
        ("held", Standing.stuck),
        ("mine", Standing.yours),
        ("busy", Standing.moving),
        ("calm", Standing.done),
    ):
        cell = _name_cell(snapshot, name)
        assert cell.plain == f"{GLYPHS[standing]} {name}"
        assert str(cell.style) == PALETTE.style(standing)


def test_the_done_cell_takes_the_projects_colour(tp: Runner, tmp_path: Path) -> None:
    snapshot = _four(tp, tmp_path)
    row = next(row for row in overview_rows(snapshot, Sort(Order.by_name)) if row.key == "held")
    done = row.cells[1]
    assert isinstance(done, Text)
    assert str(done.style) == PALETTE.style(Standing.stuck)


def test_a_heading_takes_its_worst_projects_colour(tp: Runner, tmp_path: Path) -> None:
    snapshot = _four(tp, tmp_path)
    heading = overview_rows(snapshot)[0].cells[0]
    assert isinstance(heading, Text)
    assert str(heading.style) == f"bold {PALETTE.style(Standing.stuck)}"


def test_broken_and_untracked_rows_keep_their_own_style(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path, "bad")
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    snapshot = load_snapshot(frozenset(), env_registry(), WaitReader())
    row = next(row for row in overview_rows(snapshot, Sort(Order.by_name)) if row.key == "!bad")
    assert row.cells[:2] == ("bad", "broken")


def test_the_legend_names_the_four_states_in_their_colours() -> None:
    line = legend()
    assert "stuck: nothing can move" in line.plain
    for standing in ORDER:
        assert GLYPHS[standing] in line.plain
    styles = {str(span.style) for span in line.spans}
    assert styles == {PALETTE.style(standing) for standing in ORDER}


@pytest.mark.asyncio
async def test_the_help_shows_the_legend(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        shown = str(app.screen.query_one("#help-legend", Static).render())
        assert "waits on you" in shown
