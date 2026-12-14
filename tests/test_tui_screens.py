"""The `tp ui` screens through Pilot: the Projects home, Mine, one project, Unlock, and back again."""

import json
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import DataTable, Input, Static

from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.list_screen import FOLD_WHILE_FINDING, NOTHING_YOURS
from taskplan.tui.mine_screen import MineScreen
from taskplan.tui.overview import OVERVIEW_COLUMNS
from taskplan.tui.project_screen import ProjectScreen
from taskplan.tui.projects_screen import ProjectsScreen
from taskplan.tui.tabs import TabBar
from taskplan.tui.unlock_rows import unlock_rows
from taskplan.tui.unlock_screen import UnlockScreen
from taskplan.tui.widgets import Confirm, TextPrompt
from taskplan.unlock import LABEL_WORDS, NOT_ON_MAIN, build_unlock
from taskplan.waits import WaitReader
from tests.gitrepo import commit_all
from tests.helpers import Runner, env_registry, ui_project, unlock_estate

SIZE = (120, 32)
Route = Callable[[TpApp, Pilot], Awaitable[None]]
YOU = OVERVIEW_COLUMNS.index("You")


def _app() -> TpApp:
    """Return the app over every registered project, opening on the Projects screen."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)


def _untracked(tp: Runner, tmp_path: Path, name: str) -> None:
    """Register `name` as a project with no `.plan/`."""
    root = ui_project(tp, tmp_path, name)
    shutil.rmtree(root / ".plan")


def _you(app: TpApp, project: str) -> str:
    """Return the You cell of `project`'s row on the Projects screen."""
    return str(app.screen.query_one("#projects", DataTable).get_row(project)[YOU])


def _record(root: Path, task_id: str) -> dict[str, object]:
    """Return the stored record of `task_id`."""
    for line in (root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["id"] == task_id:
            return record
    message = f"{task_id} is not in {root}; add it first"
    raise AssertionError(message)


def _cursor(app: TpApp) -> str | None:
    """Return the key of the row under the Projects screen's cursor."""
    screen = app.screen
    assert isinstance(screen, ProjectsScreen)
    return screen.cursor_key()


@pytest.mark.asyncio
async def test_opens_on_projects_grouped(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "web", "work")
    ui_project(tp, tmp_path, "api", "trust")
    _untracked(tp, tmp_path, "bare")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        table = app.screen.query_one("#projects", DataTable)
        assert [row.value for row in table.rows] == ["#trust", "api", "#work", "web"]
        line = str(app.screen.query_one("#untracked", Static).render())
        assert "bare" in line


@pytest.mark.asyncio
async def test_m_opens_mine_and_escape_returns(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("m")
        await pilot.pause()
        assert app.current_mode == "mine"
        assert app.screen.query("#queue")
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "projects"
        assert app.screen.query("#projects")
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "projects"


@pytest.mark.asyncio
async def test_counts_refresh_on_return(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Review", "--kind", "checkpoint")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _you(app, "api") == "1"
        await pilot.press("m")
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert _you(app, "api") == "0", app.notes


@pytest.mark.asyncio
async def test_projects_with_nothing_tracked(tp: Runner, tmp_path: Path) -> None:
    _untracked(tp, tmp_path, "bare")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert app.screen.query_one("#projects", DataTable).row_count == 0
        assert "bare" in str(app.screen.query_one("#untracked", Static).render())
        await pilot.press("a")
        await pilot.pause()
        assert ("warning", "select a project or a task") in app.notes


@pytest.mark.asyncio
async def test_action_on_a_project_row_says_open_it(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("a")
        await pilot.pause()
        assert ("warning", "open the project (Enter) to act on its tasks") in app.notes


@pytest.mark.asyncio
async def test_action_on_a_broken_row_says_it_cannot_be_read(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path, "bad")
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _cursor(app) == "!bad"
        await pilot.press("a")
        await pilot.pause()
        assert ("warning", "bad cannot be read; r reloads") in app.notes


@pytest.mark.asyncio
async def test_the_cursor_rests_on_projects_headings_to_fold_them(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    ui_project(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _cursor(app) == "api"
        for key, expected in (("up", "#trust"), ("down", "api"), ("down", "#work")):
            await pilot.press(key)
            await pilot.pause()
            assert _cursor(app) == expected
        await pilot.press("down", "down")
        await pilot.pause()
        assert _cursor(app) == "web"


@pytest.mark.asyncio
async def test_page_keys_reach_the_projects_headings_too(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    ui_project(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("pagedown")
        await pilot.pause()
        assert _cursor(app) == "web"
        await pilot.press("pageup")
        await pilot.pause()
        assert _cursor(app) == "#trust"
        await pilot.press("end", "home")
        await pilot.pause()
        assert _cursor(app) == "#trust"


def _staged(tp: Runner, tmp_path: Path) -> Path:
    """Register `api` with a milestone and the owner's task under it; return its root."""
    root = ui_project(tp, tmp_path, "api", "trust")
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--parent", "M-0001")
    return root


def _keys(app: TpApp, selector: str) -> list[str | None]:
    """Return the row keys of the table `selector` on the screen on top."""
    return [row.value for row in app.screen.query_one(selector, DataTable).rows]


@pytest.mark.asyncio
async def test_enter_opens_the_project(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    ui_project(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _cursor(app) == "api"
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001"]
        title = str(app.screen.query_one("#project-title", Static).render())
        assert title == "api  0% · 0 of 1 milestones  showing: remaining · 2 of 2"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ProjectsScreen)


@pytest.mark.asyncio
async def test_title_names_the_focus(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "focus", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        title = str(app.screen.query_one("#project-title", Static).render())
        assert title.startswith("api  0% · 0 of 1 milestones · focus M-0001 Stage  "), title


@pytest.mark.asyncio
async def test_enter_on_a_broken_row_says_it_cannot_be_read(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path, "bad")
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ProjectsScreen)
        assert ("warning", "bad cannot be read; r reloads") in app.notes


def _project(app: TpApp) -> ProjectScreen:
    """Return tab 3, the screen on top."""
    screen = app.screen
    assert isinstance(screen, ProjectScreen)
    return screen


def _title_cell(app: TpApp, key: str) -> str:
    """Return the Title cell of row `key` in tab 3's tree."""
    table = app.screen.query_one("#project-tree", DataTable)
    return str(table.get_row(key)[1])


@pytest.mark.asyncio
async def test_left_folds_right_unfolds(tp: Runner, tmp_path: Path) -> None:
    root = _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        screen = _project(app)
        assert screen.cursor_key() == "api:M-0001"
        await pilot.press("down")
        await pilot.pause()
        detail = screen.query_one("#project-detail", DetailPanel).shown_text()
        assert "api:T-0001 · Rotate" in detail
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0001")["priority"] == 0, app.notes
        assert screen.cursor_key() == "api:T-0001"
        await pilot.press("left")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001"]
        assert screen.cursor_key() == "api:M-0001"
        assert _title_cell(app, "api:M-0001").endswith("(1)")
        await pilot.press("right")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001"]
        assert not _title_cell(app, "api:M-0001").endswith(")")


@pytest.mark.asyncio
async def test_v_b_shows_an_agent_blocked_task(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Lint")
    tp("--project", "api", "block", "T-0001", "--reason", "waiting on a key")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["#unparented", "api:T-0001", "api:T-0002"]
        await pilot.press("v", "b")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["#unparented", "api:T-0001"]
        assert _project(app).cursor_key() == "api:T-0001"
        assert "showing: blocked · 1 of 2" in str(app.screen.query_one("#project-title").render())
        await pilot.press("u")
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, Confirm)
        assert dialog.question == "Run tp task unblock api:T-0001?"


def _done_in(tp: Runner, tmp_path: Path, name: str, group: str) -> None:
    """Register `name` with one done task and one open one."""
    ui_project(tp, tmp_path, name, group)
    tp("--project", name, "add", "Shipped", "--verify", "pass")
    tp("--project", name, "add", "Next")
    assert tp("--project", name, "start", "T-0001").code == 0
    assert tp("--project", name, "done", "T-0001").code == 0


@pytest.mark.asyncio
async def test_filter_belongs_to_the_tab(tp: Runner, tmp_path: Path) -> None:
    _done_in(tp, tmp_path, "api", "trust")
    _done_in(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["#unparented", "api:T-0002"]
        await pilot.press("v", "a")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["#unparented", "api:T-0001", "api:T-0002"]
        await pilot.press("1", "down", "down", "enter")
        await pilot.pause()
        assert _project(app).project == "web"
        assert _keys(app, "#project-tree") == ["#unparented", "web:T-0001", "web:T-0002"]
        assert "web · 50% · all" in _bar(app)


@pytest.mark.asyncio
async def test_folds_and_cursor_kept_per_project(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    ui_project(tp, tmp_path, "web", "work")
    tp("--project", "web", "add", "Stage", "--kind", "milestone")
    tp("--project", "web", "add", "Ship", "--owner", "human", "--parent", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("down", "left")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001"]
        await pilot.press("1", "down", "down", "enter")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["web:M-0001", "web:T-0001"]
        await pilot.press("down")
        await pilot.press("1", "up", "up", "enter")
        await pilot.pause()
        screen = _project(app)
        assert screen.project == "api"
        assert _keys(app, "#project-tree") == ["api:M-0001"]
        assert screen.cursor_key() == "api:M-0001"
        await pilot.press("1", "down", "down", "enter")
        await pilot.pause()
        assert screen.cursor_key() == "web:T-0001"


@pytest.mark.asyncio
async def test_title_line_says_filter_and_count(tp: Runner, tmp_path: Path) -> None:
    _done_in(tp, tmp_path, "api", "trust")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        title = str(app.screen.query_one("#project-title", Static).render())
        assert title.endswith("showing: remaining · 1 of 2"), title
        assert "api · 50% · remaining" in _bar(app)


@pytest.mark.asyncio
async def test_yours_with_nothing_yours_says_so(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("v", "y")
        await pilot.pause()
        assert _keys(app, "#project-tree") == []
        detail = app.screen.query_one("#project-detail", DetailPanel).shown_text()
        assert detail == "nothing of yours in api"
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert ("warning", "nothing of yours here") in app.notes


@pytest.mark.asyncio
async def test_brackets_move_to_the_owners_rows(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    tp("--project", "api", "add", "Lint")
    tp("--project", "api", "add", "Sign", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        screen = _project(app)
        assert screen.cursor_key() == "api:T-0001"
        await pilot.press("right_square_bracket")
        assert screen.cursor_key() == "api:T-0002"
        await pilot.press("right_square_bracket")
        assert screen.cursor_key() == "api:T-0004"
        await pilot.press("right_square_bracket")
        assert screen.cursor_key() == "api:T-0002"
        await pilot.press("left_square_bracket")
        assert screen.cursor_key() == "api:T-0004"


@pytest.mark.asyncio
async def test_brackets_skip_the_owners_done_rows(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    tp("--project", "api", "add", "Shipped", "--owner", "human", "--verify", "pass")
    tp("--project", "api", "add", "Sign", "--owner", "human")
    assert tp("--project", "api", "start", "T-0002").code == 0
    assert tp("--project", "api", "done", "T-0002").code == 0
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "v", "a")
        await pilot.pause()
        assert _keys(app, "#project-tree") == [
            "#unparented",
            "api:T-0001",
            "api:T-0002",
            "api:T-0003",
        ]
        screen = _project(app)
        assert screen.cursor_key() == "api:T-0001"
        await pilot.press("right_square_bracket")
        assert screen.cursor_key() == "api:T-0003"
        await pilot.press("left_square_bracket")
        assert screen.cursor_key() == "api:T-0001"


@pytest.mark.asyncio
async def test_enter_unfolds_the_milestone_over_the_row(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "left")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001"]
        await _to_mine(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001"]
        assert _project(app).cursor_key() == "api:T-0001"


@pytest.mark.asyncio
async def test_enter_on_a_row_the_filter_hides_notes_it(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "add", "Build", "--parent", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "v", "g")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0002"]
        await _to_mine(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert _project(app).cursor_key() == "api:M-0001"
        assert ("information", 'T-0001 is hidden by "agents" · v a shows it') in app.notes
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0002"]


@pytest.mark.asyncio
async def test_m_from_the_project_never_stacks_a_second_mine(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("m")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        await pilot.press("m")
        await pilot.pause()
        assert isinstance(app.screen, MineScreen)
        assert app.current_mode == "mine"
        assert len(app.get_screen_stack("mine")) == 1


@pytest.mark.asyncio
async def test_unreadable_project_shows_its_error(tp: Runner, tmp_path: Path) -> None:
    root = _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
        await pilot.press("r")
        await pilot.pause()
        assert _keys(app, "#project-tree") == []
        detail = app.screen.query_one("#project-detail", DetailPanel).shown_text()
        assert "api cannot be read" in detail
        title = str(app.screen.query_one("#project-title", Static).render())
        assert title == "api  cannot be read"


@pytest.mark.asyncio
async def test_detail_names_the_cli_equivalents(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path, "api", "trust")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        detail = app.screen.query_one("#projects-detail", DetailPanel).shown_text()
        assert "tp --project api status" in detail
        assert "tp --project api tree" in detail
        assert str(root) in detail
        assert "trust" in detail


async def _open_home_t1_unlock(app: TpApp, pilot: Pilot) -> None:
    """From the Projects screen, open home, whose only row is its loose T-0001, and press U."""
    await pilot.pause()
    await pilot.press("down")
    assert _cursor(app) == "home"
    await pilot.press("enter")
    await pilot.pause()
    assert _keys(app, "#project-tree") == ["#unparented", "home:T-0001"]
    assert _project(app).cursor_key() == "home:T-0001"
    await pilot.press("U")
    await pilot.pause()


@pytest.mark.asyncio
async def test_U_on_a_milestone_opens_its_chain(  # noqa: N802 - U is the key under test
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unlock_estate(tp, tmp_path, monkeypatch)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _open_home_t1_unlock(app, pilot)
        assert isinstance(app.screen, UnlockScreen), app.notes
        assert _keys(app, "#unlock")[:3] == ["home:T-0001", "api:M-0001", "api:A-0001"]
        title = str(app.screen.query_one("#unlock-title", Static).render())
        assert title.startswith("Unlock home:T-0001 Use the API")
        assert "left: 1 you" in title
        detail = app.screen.query_one("#unlock-detail", DetailPanel).shown_text()
        assert "tp plan unlock home:T-0001" in detail
        await pilot.press("down")
        await pilot.press("U")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:M-0001", "api:A-0001"]
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, UnlockScreen)
        assert _keys(app, "#unlock")[:3] == ["home:T-0001", "api:M-0001", "api:A-0001"]
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)


def _blocked_under_focus(tp: Runner, tmp_path: Path) -> None:
    """Register `api` with a focused milestone over a blocked agent task."""
    ui_project(tp, tmp_path, "api")
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Build", "--parent", "M-0001")
    tp("--project", "api", "block", "T-0001", "--reason", "waiting on a key")
    tp("--project", "api", "focus", "M-0001")


@pytest.mark.asyncio
async def test_u_on_an_unlock_row_still_unblocks(tp: Runner, tmp_path: Path) -> None:
    _blocked_under_focus(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("U")
        await pilot.pause()
        assert isinstance(app.screen, UnlockScreen), app.notes
        assert _keys(app, "#unlock") == ["api:M-0001", "api:T-0001"]
        await pilot.press("down")
        await pilot.press("u")
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, Confirm)
        assert dialog.question == "Run tp task unblock api:T-0001?"


@pytest.mark.asyncio
async def test_U_on_projects_without_focus_says_so(  # noqa: N802 - U is the key under test
    tp: Runner, tmp_path: Path
) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("U")
        await pilot.pause()
        assert isinstance(app.screen, ProjectsScreen)
        assert ("warning", "no focused milestone in api") in app.notes


def _gone_wait(tp: Runner, tmp_path: Path) -> None:
    """Give home's T-0001 a long title and a wait on `gone`, registered with no `.plan/`."""
    assert tp("projects", "add", "gone", str(tmp_path / "gone")).code == 0
    config = Path.cwd() / ".plan" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'visibility = "private"\n', encoding="utf-8"
    )
    assert tp("edit", "T-0001", "--title", "A very long target title " * 4).code == 0
    assert tp("edit", "T-0001", "--add-wait", "gone:T-0001").code == 0
    args = ["--project", "api", "edit", "M-0001", "--title", "A very long row title " * 4]
    assert tp(*args).code == 0


def _rendered(widget: Static) -> str:
    """Return every line `widget` shows on screen, joined by newlines."""
    lines = [widget.render_line(y).text for y in range(widget.size.height)]
    return "\n".join(lines)


@pytest.mark.asyncio
async def test_unlock_ids_labels_and_summary_stay_on_screen_at_80_columns(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unlock_estate(tp, tmp_path, monkeypatch)
    _gone_wait(tp, tmp_path)
    app = _app()
    stores = {name: found.tasks for name, found in app.snapshot.projects.items()}
    expected = unlock_rows(build_unlock("home:T-0001", stores, WaitReader()))
    async with app.run_test(size=(80, 24)) as pilot:
        await _open_home_t1_unlock(app, pilot)
        table = app.screen.query_one("#unlock", DataTable)
        assert table.row_count == len(expected)
        for row in expected:
            cell = table.get_row(row.key)[0]
            assert cell.plain == str(row.cells[0])
            line = table.render_line(table.get_row_index(row.key) + 1).text
            assert str(row.cells[0]) in line, line
        gone = table.render_line(table.get_row_index("gone:T-0001") + 1).text
        assert "can't read" in gone, gone
        title = _rendered(app.screen.query_one("#unlock-title", Static))
        assert "can't read" in title, title
        assert "1 you" in title, title


@pytest.mark.asyncio
async def test_projects_counts_stay_on_screen_at_80_columns(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "billing", "work")
    title = "Stage 4b: Build the ledger's import and reconciliation"
    tp("--project", "billing", "add", title, "--kind", "milestone")
    tp("--project", "billing", "add", "Pick a bank", "--owner", "human")
    tp("--project", "billing", "add", "Parse CSV", "--parent", "M-0001")
    tp("--project", "billing", "focus", "M-0001")
    app = _app()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        table = app.screen.query_one("#projects", DataTable)
        header = table.render_line(0).text
        for column in ("You", "Agents", "Blocked", "Held"):
            assert column in header, header
        cells = table.get_row("billing")
        shown = table.render_line(table.get_row_index("billing") + 1).text.split()
        expected = " ".join(str(cell) for cell in cells[:7]).split()
        assert shown[: len(expected)] == expected, shown
        assert expected[-4:] == ["1", "1", "0", "0"], expected


def _json_rows(node: dict[str, Any]) -> list[tuple[str, str]]:
    """Return `tp plan unlock --json`'s tree in pre-order, as `(id, Who cell)` pairs."""
    who = LABEL_WORDS[node["label"]]
    if node["not_on_main"]:
        who += NOT_ON_MAIN
    if node["detail"]:
        who += f": {node['detail']}"
    rows = [(node["id"], who)]
    for child in node["children"]:
        rows += _json_rows(child)
    return rows


@pytest.mark.asyncio
async def test_unlock_under_group_walks_projects_outside_it(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unlock_estate(tp, tmp_path, monkeypatch)
    assert tp("projects", "add", "home", str(Path.cwd()), "--group", "g").code == 0
    expected = _json_rows(tp("unlock", "T-0001", "--json").data["root"])
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset({"g"}), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await _open_home_t1_unlock(app, pilot)
        assert isinstance(app.screen, UnlockScreen), app.notes
        table = app.screen.query_one("#unlock", DataTable)
        shown = [(str(key.value), str(table.get_row(key)[1])) for key in table.rows]
        assert shown == expected


async def _close_a_dialog(app: TpApp, pilot: Pilot) -> None:
    """Open the note prompt over the screen in front and cancel it, so that screen resumes."""
    front = app.screen
    await pilot.press("N")
    await pilot.pause()
    assert isinstance(app.screen, TextPrompt), app.notes
    await pilot.press("escape")
    await pilot.pause()
    assert app.screen is front


def _who(app: TpApp, key: str) -> str:
    """Return the Who cell of Unlock row `key`."""
    return str(app.screen.query_one("#unlock", DataTable).get_row(key)[1])


@pytest.mark.asyncio
async def test_closing_a_dialog_over_unlock_or_project_runs_no_git_again(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = unlock_estate(tp, tmp_path, monkeypatch)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _open_home_t1_unlock(app, pilot)
        assert isinstance(app.screen, UnlockScreen), app.notes
        assert NOT_ON_MAIN in _who(app, "api:M-0001")
        commit_all(api, "chore: plan M-0001")
        await _close_a_dialog(app, pilot)
        assert NOT_ON_MAIN in _who(app, "api:M-0001")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        await _close_a_dialog(app, pilot)
        await pilot.press("U")
        await pilot.pause()
        assert NOT_ON_MAIN in _who(app, "api:M-0001")
        await pilot.press("r")
        await pilot.pause()
        assert NOT_ON_MAIN not in _who(app, "api:M-0001")


@pytest.mark.asyncio
async def test_unlock_reads_a_project_outside_group_once_per_reload(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unlock_estate(tp, tmp_path, monkeypatch)
    assert tp("projects", "add", "home", str(Path.cwd()), "--group", "g").code == 0
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset({"g"}), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await _open_home_t1_unlock(app, pilot)
        assert isinstance(app.screen, UnlockScreen), app.notes
        before = _keys(app, "#unlock")
        assert "api:A-0002" not in before
        args = ["--project", "api", "add", "Sign the contract", "--parent", "M-0001"]
        assert tp(*args).code == 0
        await _close_a_dialog(app, pilot)
        assert _keys(app, "#unlock") == before
        await pilot.press("r")
        await pilot.pause()
        assert "api:A-0002" in _keys(app, "#unlock")


@pytest.mark.asyncio
async def test_action_on_a_broken_mine_row_says_why(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path, "bad")
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("m")
        await pilot.pause()
        assert _keys(app, "#queue") == ["#broken", "!bad", "#agents"]
        await pilot.press("a")
        await pilot.pause()
        assert app.notes == [("warning", "bad cannot be read; r reloads")]
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, MineScreen)
        assert len(app.notes) == 2


@pytest.mark.asyncio
async def test_T_on_the_project_screen_says_it_is_there(  # noqa: N802 - T is the key under test
    tp: Runner, tmp_path: Path
) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        await pilot.press("T")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        assert ("warning", "already on api's Project screen") in app.notes


# Tabs


def _focused(tp: Runner, tmp_path: Path) -> Path:
    """Register `api` whose focused milestone holds the owner's task; return its root."""
    root = _staged(tp, tmp_path)
    tp("--project", "api", "focus", "M-0001")
    return root


def _bar(app: TpApp) -> str:
    """Return the text of the tab bar on the screen on top."""
    return str(app.screen.query_one(TabBar).render())


@pytest.mark.asyncio
async def test_number_keys_switch_tabs_and_keep_cursor(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    ui_project(tp, tmp_path, "web", "trust")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("down")
        assert _cursor(app) == "web"
        await pilot.press("2")
        await pilot.pause()
        assert app.current_mode == "mine"
        await pilot.press("1")
        await pilot.pause()
        assert app.current_mode == "projects"
        assert _cursor(app) == "web"
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "mine"


async def _to_mine(app: TpApp, pilot: Pilot) -> None:
    """Go to Mine, whose only task row is api:T-0001, under "Yours now"."""
    await pilot.press("m")
    await pilot.pause()
    assert _keys(app, "#queue") == ["#now", "api:T-0001", "#agents"]


async def _to_unlock(app: TpApp, pilot: Pilot) -> None:
    """Open Unlock on api's focused milestone and move to its task row."""
    await pilot.press("U")
    await pilot.pause()
    assert _keys(app, "#unlock") == ["api:M-0001", "api:T-0001"]
    await pilot.press("down")
    await pilot.pause()


async def _stay(app: TpApp, pilot: Pilot) -> None:
    """Stay on Projects, on api's row."""
    await pilot.pause()
    assert _cursor(app) == "api"


@pytest.mark.parametrize(
    ("route", "mode", "cursor"),
    [
        (_stay, "projects", None),
        (_to_mine, "mine", "api:T-0001"),
        (_to_unlock, "unlock", "api:T-0001"),
    ],
    ids=["projects", "mine", "unlock"],
)
@pytest.mark.asyncio
async def test_enter_fills_tab_3_and_escape_returns(
    tp: Runner, tmp_path: Path, route: Route, mode: str, cursor: str | None
) -> None:
    _focused(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await route(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        screen = app.screen
        assert app.current_mode == "project"
        assert isinstance(screen, ProjectScreen)
        assert screen.project == "api"
        assert "3  api" in _bar(app)
        if cursor is not None:
            assert screen.cursor_key() == cursor
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == mode


@pytest.mark.asyncio
async def test_U_fills_tab_4(tp: Runner, tmp_path: Path) -> None:  # noqa: N802 - U is the key under test
    _focused(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("U")
        await pilot.pause()
        assert app.current_mode == "unlock"
        assert "4  Unlock api:M-0001" in _bar(app)
        await pilot.press("down", "U")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:T-0001"]
        await pilot.press("1", "4")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:T-0001"]
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert app.current_mode == "unlock"
        assert _keys(app, "#unlock") == ["api:T-0001"]
        await pilot.press("escape")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:M-0001", "api:T-0001"]
        screen = app.screen
        assert isinstance(screen, UnlockScreen)
        assert screen.cursor_key() == "api:T-0001"
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "projects"


@pytest.mark.parametrize(
    ("keys", "place"),
    [((), "api:M-0001"), (("down",), "api:T-0001")],
    ids=["milestone", "task"],
)
@pytest.mark.asyncio
async def test_tab_3_comes_back_as_left(
    tp: Runner, tmp_path: Path, keys: tuple[str, ...], place: str
) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", *keys)
        await pilot.pause()
        screen = _project(app)
        assert screen.cursor_key() == place
        await pilot.press("1", "3")
        await pilot.pause()
        assert screen.cursor_key() == place
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert app.current_mode == "project"
        assert screen.cursor_key() == place


@pytest.mark.asyncio
async def test_tab_3_restores_a_project_left_for_another(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    ui_project(tp, tmp_path, "web", "work")
    tp("--project", "web", "add", "Ship", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "down")
        await pilot.pause()
        screen = _project(app)
        assert screen.cursor_key() == "api:T-0001"
        await pilot.press("1", "down", "down", "enter")
        await pilot.pause()
        assert screen.cursor_key() == "web:T-0001"
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert screen.project == "api"
        assert screen.cursor_key() == "api:T-0001"


def _corrupt(root: Path) -> None:
    """Make the project at `root` unreadable: its task store is no JSON."""
    (root / ".plan" / "tasks.jsonl").write_text("{not json\n", encoding="utf-8")


def _unplan(root: Path) -> None:
    """Take the project at `root` out of the snapshot: it has no `.plan/` any more."""
    shutil.rmtree(root / ".plan")


@pytest.mark.parametrize("breaks", [_corrupt, _unplan], ids=["corrupt", "no-plan"])
@pytest.mark.asyncio
async def test_back_to_a_project_now_unreadable(
    tp: Runner, tmp_path: Path, breaks: Callable[[Path], None]
) -> None:
    root = _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_mode == "project"
        await pilot.press("1")
        await pilot.pause()
        breaks(root)
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "project"
        title = str(app.screen.query_one("#project-title", Static).render())
        assert "cannot be read" in title, title


@pytest.mark.asyncio
async def test_digits_type_into_a_prompt(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _to_mine(app, pilot)
        await pilot.press("N")
        await pilot.pause()
        assert isinstance(app.screen, TextPrompt)
        await pilot.press("2")
        await pilot.pause()
        assert app.screen.query_one(Input).value == "2"
        assert app.current_mode == "mine"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, MineScreen)
        assert app.current_mode == "mine"


@pytest.mark.asyncio
async def test_escape_under_help_closes_it_and_stays(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _to_mine(app, pilot)
        await pilot.press("question_mark", "1")
        await pilot.pause()
        assert app.current_mode == "mine"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, MineScreen)
        assert app.current_mode == "mine"


@pytest.mark.asyncio
async def test_empty_tabs_show_a_hint(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("3")
        await pilot.pause()
        assert app.current_mode == "project"
        title = str(app.screen.query_one("#project-title", Static).render())
        assert title == "Enter on a project opens it here"
        assert app.screen.query_one("#project-detail", DetailPanel).shown_text() == ""
        await pilot.press("4")
        await pilot.pause()
        title = str(app.screen.query_one("#unlock-title", Static).render())
        assert title == "U on a task opens its chain here"
        await pilot.press("a")
        await pilot.pause()
        assert ("warning", "U on a task opens its chain here") in app.notes


@pytest.mark.asyncio
async def test_tab_bar_names_tabs(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        bar = _bar(app)
        for name in ("1  Projects", "2  Mine (1)", "3  —", "4  Unlock"):
            assert name in bar, bar


@pytest.mark.asyncio
async def test_detail_stacks_under_the_list_at_80_columns(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        column = app.screen.query_one(".list", Widget)
        detail = app.screen.query_one("#projects-detail", DetailPanel)
        assert detail.region.y > column.region.y
        await pilot.resize_terminal(120, 30)
        await pilot.pause()
        assert detail.region.y == column.region.y


def _two_projects(tp: Runner, tmp_path: Path) -> None:
    """Register `alpha` (nothing waits) and `beta` (a checkpoint waits), in that group order."""
    ui_project(tp, tmp_path, "beta", "a")
    ui_project(tp, tmp_path, "alpha", "b")
    tp("--project", "beta", "add", "Review", "--kind", "checkpoint")


@pytest.mark.asyncio
async def test_comma_n_sorts_by_name_and_bar_says_so(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _keys(app, "#projects") == ["#a", "beta", "#b", "alpha"]
        await pilot.press("comma", "n")
        await pilot.pause()
        assert _keys(app, "#projects") == ["alpha", "beta"]
        assert "by name" in _bar(app)
        await pilot.press("comma", "n")
        await pilot.pause()
        assert _keys(app, "#projects") == ["beta", "alpha"]


@pytest.mark.asyncio
async def test_sort_and_show_kept_across_tabs(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("comma", "n")
        await pilot.press("v", "o")
        await pilot.pause()
        assert _keys(app, "#projects") == ["beta"]
        await pilot.press("2")
        await pilot.pause()
        await pilot.press("1")
        await pilot.pause()
        assert _keys(app, "#projects") == ["beta"]
        assert "by name" in _bar(app)


@pytest.mark.asyncio
async def test_w_goes_to_mine_on_the_top_item(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        line = str(app.screen.query_one("#waiting", Static).render())
        assert line.startswith("▶ Waiting on you: 1 across 1 project ")
        await pilot.press("w")
        await pilot.pause()
        assert app.current_mode == "mine"
        screen = app.screen
        assert isinstance(screen, MineScreen)
        assert screen.cursor_key() == app.snapshot.queue.now[0].id


def _mine_cursor(app: TpApp) -> str | None:
    """Return the key of the row under Mine's cursor."""
    screen = app.screen
    assert isinstance(screen, MineScreen)
    return screen.cursor_key()


@pytest.mark.asyncio
async def test_enter_on_waiting_line_goes_to_mine(tp: Runner, tmp_path: Path) -> None:
    _two_projects(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.screen.query_one("#waiting").focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_mode == "mine"
        assert _mine_cursor(app) == app.snapshot.queue.now[0].id


@pytest.mark.asyncio
async def test_untracked_row_under_show_all_says_it_has_no_plan(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api")
    _untracked(tp, tmp_path, "bare")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("v", "a")
        await pilot.pause()
        assert "?bare" in _keys(app, "#projects")
        await pilot.press("down", "down")
        assert _cursor(app) == "?bare"
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_mode == "projects"
        assert any("no plan" in note.message for note in app.notes)


def _find_bar(app: TpApp) -> Input:
    """Return the find bar of the tab on top."""
    return app.screen.query_one(".find-bar", Input)


@pytest.mark.asyncio
async def test_slash_narrows_and_escape_clears(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    ui_project(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("2", "1")
        await pilot.pause()
        assert app.current_mode == "projects"
        assert not _find_bar(app).display
        await pilot.press("slash", "w", "E", "b")
        await pilot.pause()
        assert _find_bar(app).has_focus
        assert _find_bar(app).region.height == 1
        assert _keys(app, "#projects") == ["#work", "web"]
        assert _cursor(app) == "web"
        await pilot.press("q", "2", "j")
        await pilot.pause()
        assert app.is_running
        assert app.current_mode == "projects"
        assert _find_bar(app).value == "wEbq2j"
        assert _keys(app, "#projects") == []
        await pilot.press("backspace", "backspace", "backspace")
        await pilot.pause()
        assert _keys(app, "#projects") == ["#work", "web"]
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "projects"
        assert not _find_bar(app).display
        assert _find_bar(app).value == ""
        assert _keys(app, "#projects") == ["#trust", "api", "#work", "web"]
        assert _cursor(app) == "web"
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "mine"


@pytest.mark.asyncio
async def test_find_keeps_a_tasks_milestone_even_folded(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "add", "Ship", "--kind", "milestone")
    tp("--project", "api", "add", "Deploy", "--parent", "M-0002")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001", "api:M-0002"]
        await pilot.press("down")
        await pilot.pause()
        await pilot.press("slash", *"deploy")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0002", "api:T-0002"]
        assert _project(app).cursor_key() == "api:M-0002"
        await pilot.press("enter")
        await pilot.pause()
        assert _project(app).list_table.has_focus
        assert _find_bar(app).display
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert _project(app).cursor_key() == "api:M-0002"
        assert app.notes[-1].message == NOTHING_YOURS
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "project"
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001", "api:M-0002"]
        assert _project(app).cursor_key() == "api:M-0002"


@pytest.mark.asyncio
async def test_find_on_mine_keeps_the_heading_and_lands_off_it(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "add", "Renew", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("m")
        await pilot.pause()
        assert _keys(app, "#queue") == ["#now", "api:T-0001", "api:T-0002", "#agents"]
        await pilot.press("slash", *"renew")
        await pilot.pause()
        assert _keys(app, "#queue") == ["#now", "api:T-0002"]
        assert _mine_cursor(app) == "api:T-0002"
        await pilot.press("enter", "right_square_bracket")
        await pilot.pause()
        assert _mine_cursor(app) == "api:T-0002"


@pytest.mark.asyncio
async def test_find_on_unlock_keeps_a_deep_rows_whole_chain(tp: Runner, tmp_path: Path) -> None:
    _focused(tp, tmp_path)
    tp("--project", "api", "add", "Fetch the keys")
    tp("--project", "api", "edit", "T-0001", "--add-dep", "T-0002")
    tp("--project", "api", "add", "Other", "--parent", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("U")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:M-0001", "api:T-0001", "api:T-0002", "api:T-0003"]
        await pilot.press("slash", *"fetch")
        await pilot.pause()
        assert _keys(app, "#unlock") == ["api:M-0001", "api:T-0001", "api:T-0002"]


@pytest.mark.asyncio
async def test_fold_keys_change_nothing_while_finding(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "add", "Ship", "--kind", "milestone")
    tp("--project", "api", "add", "Deploy", "--parent", "M-0002")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        screen = _project(app)
        folded = screen.folded
        await pilot.press("slash", *"deploy", "enter", "down")
        await pilot.pause()
        assert screen.cursor_key() == "api:T-0002"
        for key in ("left", "right"):
            await pilot.press(key)
            await pilot.pause()
            assert screen.folded == folded
            assert screen.cursor_key() == "api:T-0002"
            assert app.notes[-1] == ("warning", FOLD_WHILE_FINDING)
        await pilot.press("escape")
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0001", "api:T-0001", "api:M-0002"]


@pytest.mark.asyncio
async def test_the_find_bar_keeps_app_keys_off(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api", "trust")
    ui_project(tp, tmp_path, "web", "work")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("slash", "a")
        await pilot.pause()
        screen = app.screen
        assert _cursor(app) == "api"
        for key in ("down", "f1", "tab"):
            await pilot.press(key)
            await pilot.pause()
            assert app.screen is screen, key
            assert _cursor(app) == "api", key
            assert _find_bar(app).has_focus, key
            assert _find_bar(app).value == "a", key


@pytest.mark.asyncio
async def test_projects_bar_and_empty_panel_name_the_show_filter(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert "by group · tracked" in _bar(app)
        await pilot.press("v", "o")
        await pilot.pause()
        assert _keys(app, "#projects") == []
        assert "by group · yours" in _bar(app)
        text = app.screen.query_one("#projects-detail", DetailPanel).shown_text()
        assert text == "No project here waits on you. v a shows every project."


@pytest.mark.asyncio
async def test_find_on_the_project_tab_matches_the_qualified_id(tp: Runner, tmp_path: Path) -> None:
    _staged(tp, tmp_path)
    tp("--project", "api", "add", "Ship", "--kind", "milestone")
    tp("--project", "api", "add", "Deploy", "--parent", "M-0002")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("slash")
        await pilot.pause()
        _find_bar(app).value = "api:T-0002"
        await pilot.pause()
        assert _keys(app, "#project-tree") == ["api:M-0002", "api:T-0002"]
