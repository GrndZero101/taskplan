"""The summary strip at the top of the Projects tab: how far every listed project has got."""

from pathlib import Path

import pytest
from textual.widgets import Static

from taskplan.tui.app import TpApp
from taskplan.tui.data import Snapshot, load_snapshot
from taskplan.tui.overview import NOTHING_YOURS_HERE, project_detail
from taskplan.tui.sorting import ProjectsShow
from taskplan.tui.summary_strip import summary_line
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (140, 32)
EMPTY_BAR = "░" * 8


def _snapshot(groups: frozenset[str] = frozenset()) -> Snapshot:
    """Return the snapshot of every registered project in `groups`."""
    return load_snapshot(groups, env_registry(), WaitReader())


def _two_projects(tp: Runner, tmp_path: Path) -> None:
    """Register `beta`, where a task waits on a checkpoint, and `alpha`, with one done task."""
    ui_project(tp, tmp_path, "beta", "a")
    ui_project(tp, tmp_path, "alpha", "b")
    assert tp("--project", "beta", "add", "Review", "--kind", "checkpoint").code == 0
    assert tp("--project", "beta", "add", "Ship", "--dep", "C-0001").code == 0
    assert tp("--project", "alpha", "add", "Phase", "--kind", "milestone").code == 0
    assert (
        tp("--project", "alpha", "add", "Tidy", "--parent", "M-0001", "--verify", "pass").code == 0
    )
    assert tp("--project", "alpha", "start", "T-0001").code == 0
    assert tp("--project", "alpha", "done", "T-0001").code == 0


def test_the_strip_totals_every_project(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    line = summary_line(_snapshot(), ProjectsShow.tracked).plain
    # Three tasks of work, one done: alpha's T-0001. beta's T-0001 waits on its checkpoint.
    assert line == (
        "Overall  ███░░░░░ 33%   Milestones 0/1 (0%)   Tasks 1/2 (50%)   "
        "Checkpoints 0/1 (0%)   Yours 1 now · holding 1 of 2 left (50%)"
    )


def test_with_no_work_counts_have_no_percent_and_nothing_is_yours(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path, "alpha")
    line = summary_line(_snapshot(), ProjectsShow.tracked).plain
    assert line == f"Overall  {EMPTY_BAR} -   Milestones 0/0   Tasks 0/0   Checkpoints 0/0"


def test_showing_only_yours_totals_those_and_reads_shown(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    line = summary_line(_snapshot(), ProjectsShow.yours).plain
    # Only beta waits on the owner: its checkpoint and the task behind it.
    assert line == (
        f"Shown  {EMPTY_BAR} 0%   Milestones 0/0   Tasks 0/1 (0%)   Checkpoints 0/1 (0%)   "
        "Yours 1 now · holding 1 of 2 left (50%)"
    )


def test_a_snapshot_of_some_groups_reads_shown(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    line = summary_line(_snapshot(frozenset({"b"})), ProjectsShow.tracked).plain
    assert line == (
        "Shown  ████████ 100%   Milestones 0/1 (0%)   Tasks 1/1 (100%)   Checkpoints 0/0"
    )


@pytest.mark.asyncio
async def test_the_projects_tab_opens_with_the_strip_and_r_refreshes_it(
    tp: Runner, tmp_path: Path
) -> None:
    _two_projects(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        strip = app.screen.query_one("#summary", Static)
        assert "Tasks 1/2 (50%)" in str(strip.render())
        assert tp("--project", "alpha", "add", "More").code == 0
        await pilot.press("r")
        await pilot.pause()
        assert "Tasks 1/3 (33%)" in str(strip.render())


def test_a_projects_detail_says_what_is_yours_and_what_it_holds(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    snapshot = _snapshot()
    beta = project_detail(snapshot, "beta", ProjectsShow.tracked).splitlines()
    assert "Yours 1 now · holding 1 of 2 left (50%)" in beta
    alpha = project_detail(snapshot, "alpha", ProjectsShow.tracked).splitlines()
    assert NOTHING_YOURS_HERE in alpha
