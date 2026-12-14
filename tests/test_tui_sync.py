"""T-0132: `S` on tp ui's Projects tab fetches every project off the screen and marks each one.

The markers' wording and the rows they land in are checked without Textual; the app is driven with
Pilot and a syncer that waits on an event, so a test can look at the screen while the fetch runs.
No test touches git or the network: the syncer stands in for `project_sync.sync_projects`.
"""

import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from rich.text import Text
from textual.widgets import DataTable

from taskplan.project_sync import ProjectSync, SyncOutcome
from taskplan.registry_check import EntryState
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.keys import KEYS, Tab, tab_refusal
from taskplan.tui.overview import OVERVIEW_COLUMNS, SYNC_CELL
from taskplan.tui.palette import palette_entries
from taskplan.tui.rows import Row
from taskplan.tui.sync_marks import (
    NOT_SYNCED,
    palette_from,
    sync_cell,
    sync_line,
    sync_note,
    with_sync,
)
from taskplan.tui.sync_states import listed_states
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (160, 32)
_WAIT = 5.0


def _row(  # noqa: PLR0913 - one keyword per field a test sets
    name: str = "api",
    *,
    outcome: SyncOutcome = "ok",
    ahead: int = 0,
    behind: int = 0,
    dirty: bool = False,
    reason: str | None = None,
) -> ProjectSync:
    """Return a sync row on main tracking origin/main, `ok` and in step unless told otherwise."""
    return ProjectSync(name, "/r", outcome, "main", "origin/main", ahead, behind, dirty, reason)


def test_a_project_never_synced_has_an_empty_cell() -> None:
    assert sync_cell(None).plain == ""
    assert sync_line(None) == NOT_SYNCED


def test_the_cell_marks_ahead_behind_and_dirty() -> None:
    cell = sync_cell(_row(ahead=2, behind=1, dirty=True))
    assert cell.plain == " ↑2   ↓1   dirty "


def test_a_clean_project_in_step_says_so() -> None:
    assert sync_cell(_row()).plain.strip() == "in step"


@pytest.mark.parametrize(
    ("outcome", "word"),
    [("failed", "fetch failed"), ("no-upstream", "no upstream"), ("skipped", "skipped")],
)
def test_a_project_the_fetch_could_not_place_names_why(outcome: SyncOutcome, word: str) -> None:
    row = _row(outcome=outcome, reason="because")
    assert sync_cell(row).plain.strip() == word
    assert sync_line(row) == f"Sync: {word}: because"


def test_the_chips_take_the_themes_colours() -> None:
    palette = palette_from({"text-warning": "#ffaa00", "surface-lighten-1": "#313244"})
    cell = sync_cell(_row(behind=3), palette)
    assert "#ffaa00 on #313244" in str(cell.spans[0].style)


def test_the_detail_line_names_the_branch_and_its_upstream() -> None:
    assert sync_line(_row(ahead=1)) == "Sync: main → origin/main · ↑1"


def test_the_note_counts_the_behind_and_names_the_failed() -> None:
    rows = [_row("a", behind=1), _row("b", outcome="failed"), _row("c")]
    assert sync_note(rows) == "fetched 3 projects · 1 behind · 1 failed: b"
    assert sync_note([_row("a")]) == "fetched 1 project"


def test_only_synced_project_rows_get_markers() -> None:
    blank = ("",) * len(OVERVIEW_COLUMNS)
    rows = [Row("#group", blank), Row("api", blank), Row("web", blank)]
    filled = with_sync(rows, {"api": _row(behind=1)}, SYNC_CELL)
    assert filled[0] == rows[0]
    assert filled[2] == rows[2]
    cell = filled[1].cells[SYNC_CELL]
    assert isinstance(cell, Text)
    assert cell.plain.strip() == "↓1"


def test_the_sync_key_is_in_the_palette_and_only_on_projects() -> None:
    assert "sync" in [entry.action for entry in palette_entries(KEYS)]
    refused = tab_refusal("sync", Tab.mine)
    assert refused is not None
    assert "Projects tab only" in refused
    assert tab_refusal("sync", Tab.projects) is None


def test_s_fetches_only_the_projects_the_tab_loaded(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", group="one")
    ui_project(tp, tmp_path, "web", group="two")
    registry = env_registry()
    snapshot = load_snapshot(frozenset({"one"}), registry, WaitReader())
    assert [state.name for state in listed_states(registry, snapshot)] == ["api"]


class _HeldSyncer:
    """A syncer that waits for `release` before answering, recording each call."""

    def __init__(self, answer: Callable[[list[EntryState]], list[ProjectSync]]) -> None:
        self.release = threading.Event()
        self.calls: list[list[str]] = []
        self.answer = answer

    def __call__(self, states: list[EntryState]) -> list[ProjectSync]:
        self.calls.append([state.name for state in states])
        assert self.release.wait(_WAIT), "the test never released the sync"
        return self.answer(states)


def _behind_and_dirty(states: list[EntryState]) -> list[ProjectSync]:
    return [_row(state.name, behind=2, dirty=True) for state in states]


def _app(syncer: _HeldSyncer) -> TpApp:
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, syncer=syncer)


def _sync_cell(app: TpApp, project: str) -> str:
    table = app.screen.query_one("#projects", DataTable)
    cell = table.get_row(project)[SYNC_CELL]
    return cell.plain if isinstance(cell, Text) else str(cell)


def _detail(app: TpApp) -> str:
    return app.screen.query_one("#projects-detail", DetailPanel).shown_text()


@pytest.mark.asyncio
async def test_s_syncs_off_the_screen_and_the_markers_follow(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api")
    ui_project(tp, tmp_path, "web")
    syncer = _HeldSyncer(_behind_and_dirty)
    app = _app(syncer)
    async with app.run_test(size=SIZE) as pilot:
        assert _sync_cell(app, "api") == ""
        await pilot.press("S")
        await pilot.pause()
        assert app.syncing
        table = app.screen.query_one("#projects", DataTable)
        before = table.cursor_row
        await pilot.press("down")  # the screen answers while the fetch waits
        await pilot.pause()
        assert table.cursor_row != before
        await pilot.press("S")
        assert any("already running" in note.message for note in app.notes)
        syncer.release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not app.syncing
        assert syncer.calls == [["api", "web"]]
        assert _sync_cell(app, "api").split() == ["↓2", "dirty"]
        assert _sync_cell(app, "web").split() == ["↓2", "dirty"]
        assert any("fetched 2 projects · 2 behind" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_the_detail_pane_offers_the_sync_chip_and_says_the_state(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path, "api")
    syncer = _HeldSyncer(_behind_and_dirty)
    syncer.release.set()
    app = _app(syncer)
    async with app.run_test(size=SIZE) as pilot:
        app.screen.query_one("#projects", DataTable).move_cursor(row=1)
        await pilot.pause()
        assert "S sync" in _detail(app)
        assert NOT_SYNCED in _detail(app)
        await app.run_action("sync")  # what a click on the chip, or the palette's line, runs
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Sync: main → origin/main · ↓2 dirty" in _detail(app)


@pytest.mark.asyncio
async def test_s_elsewhere_says_it_works_on_projects(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api")
    syncer = _HeldSyncer(_behind_and_dirty)
    app = _app(syncer)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("2")
        await pilot.press("S")
        await pilot.pause()
        assert syncer.calls == []
        assert any("Projects tab only" in note.message for note in app.notes)
