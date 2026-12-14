"""`tp ui` keeps the owner's place when it reads the plan again after work done elsewhere."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from textual.widgets import DataTable

from taskplan.launching import Launch
from taskplan.tui import app as app_module
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.list_screen import ListScreen
from taskplan.tui.start import MINE
from taskplan.tui.widgets import Confirm
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
SHORT = (120, 14)


def _app() -> TpApp:
    """Return the app over every registered project, opening on Mine."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry, start=MINE)


def _queue(app: TpApp) -> DataTable:
    """Return Mine's table."""
    return app.screen.query_one("#queue", DataTable)


def _task_keys(app: TpApp) -> list[str]:
    """Return the keys of Mine's task rows, without its headings."""
    keys = [str(row.value) for row in _queue(app).rows]
    return [key for key in keys if not key.startswith("#")]


def _selected_id(app: TpApp) -> str | None:
    """Return the id of the task under the cursor, or None."""
    current = app.selected()
    return current.task.id if current is not None else None


def _add_human(tp: Runner, *titles: str) -> None:
    """Add a task the owner does to `api` for each title."""
    for title in titles:
        assert tp("--project", "api", "add", title, "--owner", "human").code == 0


@pytest.mark.asyncio
async def test_reload_keeps_the_task_when_another_session_reorders(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second", "Third")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("down")
        await pilot.pause()
        assert _selected_id(app) == "T-0002"
        assert tp("--project", "api", "edit", "T-0003", "--priority", "0").code == 0
        app.action_reload()
        await pilot.pause()
        assert _selected_id(app) == "T-0002"


@pytest.mark.asyncio
async def test_reload_moves_to_the_nearest_row_when_the_task_leaves(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second", "Third")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("down", "down")
        await pilot.pause()
        assert _selected_id(app) == "T-0003"
        assert tp("--project", "api", "cancel", "T-0003", "--reason", "gone").code == 0
        app.action_reload()
        await pilot.pause()
        assert _selected_id(app) == "T-0002"


@pytest.mark.asyncio
async def test_reload_keeps_the_scroll(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, *[f"Task {number}" for number in range(1, 31)])
    app = _app()
    async with app.run_test(size=SHORT) as pilot:
        await pilot.press(*["down"] * 20)
        await pilot.pause()
        await pilot.press(*["up"] * 3)
        await pilot.pause()
        table = _queue(app)
        scrolled = table.scroll_y
        selected = _selected_id(app)
        assert scrolled > 0
        _add_human(tp, "Late arrival")
        app.action_reload()
        await pilot.pause()
        assert _selected_id(app) == selected
        assert table.scroll_y == scrolled


@pytest.mark.asyncio
async def test_reload_leaves_the_find_bar_and_its_text(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "Rotate keys", "Renew cert", "Rotate tokens")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("slash", *"rotate")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ListScreen)
        assert screen.find_bar.display
        _add_human(tp, "Rotate passwords")
        app.action_reload()
        await pilot.pause()
        assert screen.find_bar.display
        assert screen.find_bar.value == "rotate"
        assert app.focused is screen.find_bar
        assert _task_keys(app) == ["api:T-0001", "api:T-0003", "api:T-0004"]


@pytest.mark.asyncio
async def test_reload_under_a_dialog_leaves_it_open(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "Rotate")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        _add_human(tp, "Another")
        app.action_reload()
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        await pilot.press("escape")
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001", "api:T-0002"]


class SuspendingApp(TpApp):
    """The app with a suspend that works headless, as a real terminal's does."""

    CSS_PATH = Path(app_module.__file__).with_name("tp.tcss")  # relative paths resolve per class

    @contextmanager
    def suspend(self) -> Generator[None]:
        """Suspend nothing, so an inline launch runs under Pilot."""
        yield


class WorkingStarter:
    """Stands in for `launching.start`: does what claude would, closing a task, and records it."""

    def __init__(self, tp: Runner) -> None:
        """Keep the runner to act on the store with."""
        self.tp = tp
        self.started: list[Launch] = []

    def __call__(self, launch: Launch, cwd: Path) -> None:
        """Cancel T-0001 as a session in the launched program would."""
        del cwd
        self.started.append(launch)
        assert self.tp("--project", "api", "cancel", "T-0001", "--reason", "done").code == 0


def _launch_app(starter: WorkingStarter, environ: dict[str, str]) -> TpApp:
    """Return the app with a suspend that works headless and `starter` for launches."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return SuspendingApp(snapshot, registry, start=MINE, environ=environ, starter=starter)


@pytest.mark.asyncio
async def test_an_inline_launch_reads_the_plan_again_when_it_returns(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second")
    starter = WorkingStarter(tp)
    app = _launch_app(starter, {"SHELL": "/bin/zsh"})
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001", "api:T-0002"]
        await pilot.press("A", "c")
        await pilot.pause()
        assert len(starter.started) == 1
        assert starter.started[0].inline
        assert _task_keys(app) == ["api:T-0002"]


@pytest.mark.asyncio
async def test_a_detached_launch_does_not_reload_at_once(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second")
    starter = WorkingStarter(tp)
    app = _launch_app(starter, {"TMUX": "tmux-socket,1,0", "SHELL": "/bin/zsh"})
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("A", "c")
        await pilot.pause()
        assert len(starter.started) == 1
        assert not starter.started[0].inline
        assert _task_keys(app) == ["api:T-0001", "api:T-0002"]


# Polling the plan files


def _quiet_app() -> TpApp:
    """Return the app with its timer off, so a test polls by hand."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, poll_seconds=0)


@pytest.mark.asyncio
async def test_a_poll_shows_work_another_session_did(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second")
    app = _quiet_app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert tp("--project", "api", "cancel", "T-0001", "--reason", "done").code == 0
        app.poll_plans()
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0002"]


@pytest.mark.asyncio
async def test_a_poll_reads_only_the_project_that_changed(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    ui_project(tp, tmp_path, name="web")
    _add_human(tp, "First")
    app = _quiet_app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        web = app.snapshot.projects["web"]
        assert tp("--project", "api", "cancel", "T-0001", "--reason", "done").code == 0
        app.poll_plans()
        await pilot.pause()
        assert app.snapshot.projects["web"] is web
        assert _task_keys(app) == []


@pytest.mark.asyncio
async def test_an_unchanged_poll_reads_nothing(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First")
    app = _quiet_app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        before = app.snapshot
        app.poll_plans()
        await pilot.pause()
        assert app.snapshot is before


@pytest.mark.asyncio
async def test_an_unreadable_project_keeps_its_last_read_and_is_tried_again(
    tp: Runner, tmp_path: Path
) -> None:
    root = ui_project(tp, tmp_path)
    _add_human(tp, "First")
    app = _quiet_app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        tasks = root / ".plan" / "tasks.jsonl"
        good = tasks.read_text(encoding="utf-8")
        tasks.write_text("{not json\n", encoding="utf-8")
        app.poll_plans()
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001"]
        assert "api" in app.snapshot.projects
        assert not [note for note in app.notes if note.severity == "error"]
        tasks.write_text(good, encoding="utf-8")
        assert tp("--project", "api", "cancel", "T-0001", "--reason", "done").code == 0
        app.poll_plans()
        await pilot.pause()
        assert _task_keys(app) == []


@pytest.mark.asyncio
async def test_a_write_from_the_tui_is_not_read_twice(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_human(tp, "First", "Second")
    app = _quiet_app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        after_write = app.snapshot
        app.poll_plans()
        await pilot.pause()
        assert app.snapshot is after_write


def test_the_timer_polls_every_two_seconds_by_default(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    assert _app().poll_seconds == pytest.approx(2.0)
