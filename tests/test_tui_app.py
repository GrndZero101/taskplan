"""The `tp ui` app through Pilot: the queue, the detail pane, and acting on the selection."""

import json
import sys
import threading
from pathlib import Path

import pytest
from rich.color import Color as RichColor
from rich.color_triplet import ColorTriplet
from rich.segment import Segment
from textual import events
from textual.color import Color
from textual.pilot import Pilot
from textual.widgets import DataTable, OptionList, Static

from taskplan import actions
from taskplan.commands.ui import screen_logging
from taskplan.launching import Launch, LaunchError, shell_for
from taskplan.logging_setup import configure_logging
from taskplan.options import Runtime
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.keymap import ChordMenu, HelpScreen
from taskplan.tui.keys import help_rows
from taskplan.tui.list_screen import FindBar, ListScreen
from taskplan.tui.mine_screen import MineScreen
from taskplan.tui.palette import palette_entries
from taskplan.tui.project_screen import ProjectScreen
from taskplan.tui.projects_screen import ProjectsScreen
from taskplan.tui.start import MINE
from taskplan.tui.tabs import TabBar
from taskplan.tui.unlock_screen import UnlockScreen
from taskplan.tui.widgets import Choice, Confirm, TextPrompt
from taskplan.waits import WaitReader
from tests.helpers import BAD_CMD, OK_CMD, Runner, env_registry, ui_project

SIZE = (120, 32)
MAX_PAUSES = 200
PAUSE_SECONDS = 0.025


def _app() -> TpApp:
    """Return the app over every registered project."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry, start=MINE)


def _task_keys(app: TpApp) -> list[str]:
    """Return the keys of Mine's task rows, without its headings."""
    table = app.screen.query_one("#queue", DataTable)
    keys = [str(row.value) for row in table.rows]
    return [key for key in keys if not key.startswith("#")]


def _record(root: Path, task_id: str) -> dict[str, object]:
    """Return the stored record of `task_id`."""
    lines = (root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    found = [json.loads(line) for line in lines if json.loads(line)["id"] == task_id]
    return found[0]


async def _menu_shown(app: TpApp, pilot: Pilot, *, shown: bool) -> bool:
    """Pause until the ChordMenu is (or is not) the screen; False if it never gets there.

    A loaded machine can take several frames to push or pop the menu, so one pause is not enough.
    """
    for _ in range(MAX_PAUSES):
        if isinstance(app.screen, ChordMenu) == shown:
            return True
        await pilot.pause(PAUSE_SECONDS)
    return isinstance(app.screen, ChordMenu) == shown


@pytest.mark.asyncio
async def test_queue_lists_now_then_coming(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build", "--json")
    tp("--project", "api", "add", "Review", "--kind", "checkpoint", "--dep", "T-0001")
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        table = app.screen.query_one("#queue", DataTable)
        keys = [row.value for row in table.rows]
        assert keys == ["#now", "api:T-0002", "#next", "api:C-0001", "#agents"]


@pytest.mark.asyncio
async def test_empty_state(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _task_keys(app) == []
        assert "Nothing waits on you" in app.screen.query_one("#detail", DetailPanel).shown_text()
        await pilot.press("a")
        await pilot.pause()


@pytest.mark.asyncio
async def test_approve_confirms_then_closes(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Review", "--kind", "checkpoint")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("a")
        await pilot.pause()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "C-0001")["status"] == "done", app.notes
        assert _task_keys(app) == []


@pytest.mark.asyncio
async def test_verify_failure_keeps_item(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Review", "--kind", "checkpoint", "--verify", BAD_CMD)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("a", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "C-0001")["status"] == "todo"
        assert _task_keys(app) == ["api:C-0001"]
        assert any("verify" in note.message.lower() for note in app.notes)


@pytest.mark.asyncio
async def test_stale_task_refusal_notifies(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    tp("--project", "api", "cancel", "T-0001", "--reason", "gone")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("d", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert any(note.severity == "error" for note in app.notes)
        assert _task_keys(app) == []


@pytest.mark.asyncio
async def test_answer_records_text(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Decide")
    tp("--project", "api", "ask", "T-0001", "Docker inside?")
    tp("--project", "api", "block", "T-0001", "--needs-decision", "--reason", "asked")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("n")
        await pilot.pause()
        await pilot.press("n", "o", "enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        questions = _record(root, "T-0001")["questions"]
        assert isinstance(questions, list)
        assert questions[0]["answer"] == "no", app.notes


@pytest.mark.asyncio
async def test_priority_choice(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0001")["priority"] == 0


@pytest.mark.asyncio
async def test_key_not_applicable_says_why(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("a")
        await pilot.pause()
        assert any("checkpoint" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_detail_shows_the_command(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Review", "--kind", "checkpoint")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert (
            "$ tp task approve api:C-0001"
            in app.screen.query_one("#detail", DetailPanel).shown_text()
        )


class Starter:
    """Stands in for `launching.start`, keeping each launch instead of running it."""

    def __init__(self) -> None:
        """Start with nothing started."""
        self.started: list[tuple[Launch, Path]] = []

    def __call__(self, launch: Launch, cwd: Path) -> None:
        """Record `launch`."""
        self.started.append((launch, cwd))


class FailingStarter:
    """Stands in for `launching.start` with a program that is not there."""

    def __call__(self, launch: Launch, cwd: Path) -> None:
        """Fail as a missing program does."""
        del cwd
        raise LaunchError(launch.argv[0], FileNotFoundError(2, "No such file", launch.argv[0]))


def _launch_app(environ: dict[str, str], starter: Starter | FailingStarter) -> TpApp:
    """Return the app with `environ` and a recording starter."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, environ=environ, starter=starter)


@pytest.mark.asyncio
async def test_t_in_tmux_splits_a_pane(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    starter = Starter()
    # Both shells set, so the window runs a known one on any OS: `shell_for` picks per platform.
    environ = {"TMUX": "tmux-socket,1,0", "SHELL": "/bin/zsh", "COMSPEC": "C:\\Windows\\cmd.exe"}
    app = _launch_app(environ, starter)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
    launch, cwd = starter.started[0]
    assert launch.argv == [
        "tmux",
        "split-window",
        "-h",
        "-P",
        "-F",
        "#{pane_id}",
        "-c",
        str(root),
        shell_for(environ),
    ]
    assert cwd == root


@pytest.mark.skipif(sys.platform in {"win32", "darwin"}, reason="these always have a display")
@pytest.mark.asyncio
async def test_o_without_display_shows_and_copies_the_link(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    desc = "See https://docs.example/run and https://docs.example/other"
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", desc)
    starter = Starter()
    app = _launch_app({}, starter)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("o")
        await pilot.pause()
        await pilot.press("down", "enter")
        await pilot.pause()
        assert app.clipboard == "https://docs.example/other"
    assert starter.started == []
    assert any("https://docs.example/other" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_inline_unsupported_names_the_launch_table(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    starter = Starter()
    app = _launch_app({"SHELL": "/bin/zsh"}, starter)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("A", "c")
        await pilot.pause()
    assert starter.started == []
    assert any("[launch]" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_T_from_mine_opens_the_project(tp: Runner, tmp_path: Path) -> None:  # noqa: N802 - T is the key
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--parent", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("T")
        await pilot.pause()
        tree = app.screen.query_one("#project-tree", DataTable)
        assert [row.value for row in tree.rows] == ["api:M-0001", "api:T-0001"]
        assert tree.cursor_row == 1
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0001")["priority"] == 0
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen.query("#queue")


# Review fixes


@pytest.mark.asyncio
async def test_markup_in_task_text_is_shown_as_text(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    desc = "See https://a.example/[/x] and https://b.example/[bold]y"
    tp("--project", "api", "add", "Close [/b] tag", "--owner", "human", "--desc", desc)
    app = _launch_app({}, Starter())
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001"]
        await pilot.press("o")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()


@pytest.mark.asyncio
async def test_actions_write_nothing_to_stderr(
    tp: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    configure_logging()
    capsys.readouterr()
    app = _app()
    with screen_logging(app):
        async with app.run_test(size=SIZE) as pilot:
            await pilot.press("p")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
    assert _record(root, "T-0001")["priority"] == 0
    assert capsys.readouterr().err == ""


@pytest.mark.asyncio
async def test_a_missing_program_is_reported_not_raised(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    environ = {"TMUX": "x", "SHELL": "/bin/zsh"}
    app = _launch_app(environ, FailingStarter())
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
    assert any("cannot start" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_failed_verify_output_stays_in_the_detail(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Review", "--kind", "checkpoint", "--verify", BAD_CMD)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("a", "enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "boom" in app.screen.query_one("#detail", DetailPanel).shown_text()


@pytest.mark.asyncio
async def test_project_tree_shows_the_detail(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--parent", "M-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        detail = app.screen.query_one("#project-detail", DetailPanel).shown_text()
        assert "api:T-0001 · Rotate" in detail
        await pilot.press("up")
        await pilot.pause()
        assert (
            "api:M-0001 · Stage"
            in app.screen.query_one("#project-detail", DetailPanel).shown_text()
        )


@pytest.mark.asyncio
async def test_cursor_follows_its_task_after_a_reload(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "First", "--owner", "human")
    tp("--project", "api", "add", "Second", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001", "api:T-0002"]
        await pilot.press("down", "p")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0002", "api:T-0001"]
        current = app.selected()
        assert current is not None
        assert current.task.id == "T-0002"


@pytest.mark.asyncio
async def test_question_mark_lists_every_key(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        table = app.screen.query_one("#help-keys", DataTable)
        cells: set[str] = set()
        for index in range(table.row_count):
            cells.update(str(cell) for cell in table.get_row_at(index))
        for _, label, text in help_rows():
            assert label in cells, label
            assert any(text in cell for cell in cells), text
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)


@pytest.mark.asyncio
async def test_y_opens_the_copy_menu_and_i_copies_the_task_id(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("y")
        await pilot.pause()
        assert isinstance(app.screen, ChordMenu)
        await pilot.press("i")
        await pilot.pause()
        assert app.clipboard == "api:T-0001"
        assert not isinstance(app.screen, ChordMenu)


@pytest.mark.asyncio
async def test_chord_menu_cancels_on_other_key(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("y")
        assert await _menu_shown(app, pilot, shown=True)
        await pilot.press("z")
        assert await _menu_shown(app, pilot, shown=False)
        assert app.clipboard == ""


@pytest.mark.asyncio
async def test_keys_queued_on_a_closing_chord_menu_are_ignored(tp: Runner, tmp_path: Path) -> None:
    """Keys typed fast can reach a menu after it chose; only the first acts, the tab stays."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("c")
        assert await _menu_shown(app, pilot, shown=True)
        menu = app.screen
        for _ in range(3):
            menu.post_message(events.Key("i", "i"))
        assert await _menu_shown(app, pilot, shown=False)
        await pilot.pause()
        assert app.is_running
        assert app.clipboard == "api:T-0001"
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_a_double_enter_on_a_confirm_closes_it_once(tp: Runner, tmp_path: Path) -> None:
    """Two Enters reaching a confirm dialog at once close it once and leave the tab."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        dialog = app.screen
        dialog.action_answer(value=False)  # Enter and Escape both reaching it before it has gone
        dialog.action_answer(value=False)
        await pilot.pause()
        await pilot.pause()
        assert app.is_running
        assert not isinstance(app.screen, Confirm)
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_a_chord_menu_takes_arrows_and_enter(tp: Runner, tmp_path: Path) -> None:
    """Someone who does not know the letters moves down the copy menu and presses Enter."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("c")
        assert await _menu_shown(app, pilot, shown=True)
        menu = app.screen
        assert isinstance(menu, ChordMenu)
        target = next(index for index, chord in enumerate(menu.chords) if chord.key == "i")
        for _ in range(target):
            await pilot.press("down")
        await pilot.press("enter")
        assert await _menu_shown(app, pilot, shown=False)
        await pilot.pause()
        assert app.clipboard == "api:T-0001"


@pytest.mark.asyncio
async def test_a_click_on_a_chord_menu_line_runs_it(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("c")
        assert await _menu_shown(app, pilot, shown=True)
        menu = app.screen
        assert isinstance(menu, ChordMenu)
        target = next(index for index, chord in enumerate(menu.chords) if chord.key == "i")
        await pilot.click(OptionList, offset=(2, target))
        assert await _menu_shown(app, pilot, shown=False)
        await pilot.pause()
        assert app.clipboard == "api:T-0001"


@pytest.mark.asyncio
async def test_j_and_k_move_the_cursor(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "One", "--owner", "human")
    tp("--project", "api", "add", "Two", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        table = app.screen.query_one("#queue", DataTable)
        await pilot.pause()
        assert table.cursor_row == 1  # off the "Yours now" heading
        await pilot.press("j")
        assert table.cursor_row == 2
        await pilot.press("k")
        assert table.cursor_row == 1
        await pilot.press("G")
        await pilot.pause()
        assert table.cursor_row == 2  # the last task row, above the agents' line
        await pilot.press("g", "g")
        await pilot.pause()
        assert table.cursor_row == 1


@pytest.mark.asyncio
async def test_keys_do_nothing_under_help(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("question_mark", "d")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)


@pytest.mark.asyncio
async def test_keys_do_nothing_under_confirm(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        assert not any(note.message == "reloaded" for note in app.notes)


# The detail panel: numbered runbook, action row, Space menu, copy menu


RUNBOOK = "Rotate the key:\n\n```sh\nssh nas\n```\n\nThen:\n\n```sh\nsystemctl restart api\ncurl -f localhost\n```\n"


def _panel(app: TpApp, selector: str = "#detail") -> DetailPanel:
    """Return the shown tab's detail panel."""
    return app.screen.query_one(selector, DetailPanel)


@pytest.mark.asyncio
async def test_copy_menu_copies_block_2(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert isinstance(app.screen, ChordMenu)
        assert [chord.key for chord in app.screen.chords] == [*"jkch", "1", "2", "i", "m"]
        await pilot.press("2")
        await pilot.pause()
        assert app.clipboard == "systemctl restart api\ncurl -f localhost"


@pytest.mark.asyncio
async def test_copy_note_is_one_line(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("y", "2")
        await pilot.pause()
        message = app.notes[-1].message
        assert message == "copied block 2 of 2: systemctl restart api…"
        await pilot.press("Y")
        await pilot.pause()
        assert app.clipboard == "tp task done api:T-0001 --force-start"
        assert app.notes[-1].message == f"copied {app.clipboard}"


@pytest.mark.asyncio
async def test_space_lists_refused_actions_with_reasons(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--dep", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("space")
        await pilot.pause()
        assert isinstance(app.screen, Choice)
        lines = app.screen.options
        assert lines[0] == "a approve: only an open checkpoint can be approved"
        assert lines[1].startswith("d done: T-0002 depends on unfinished")
        assert "N note" in lines
        options = app.screen.query_one(OptionList)
        options.highlighted = 1
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, Choice)
        assert app.notes[-1].message.startswith("T-0002 depends on unfinished")
        await pilot.press("space")
        await pilot.pause()
        app.screen.query_one(OptionList).highlighted = lines.index("N note")
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, TextPrompt)


@pytest.mark.asyncio
async def test_action_row_hides_approve_on_a_task(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", RUNBOOK)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        row = _panel(app).view.row
        assert row.startswith("d done  N note")
        assert "a approve" not in row
        assert row.endswith("· Space: all")
        assert "curl -f localhost" in _panel(app).shown_text()


@pytest.mark.asyncio
async def test_detail_scrolls_with_its_keys(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    steps = "\n\n".join(f"Step {number}." for number in range(60))
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--desc", steps)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        scroller = _panel(app).scroller
        assert scroller.scroll_y == 0
        await pilot.press("shift+down", "shift+down")
        await pilot.pause()
        assert scroller.scroll_y > 0
        down = scroller.scroll_y
        await pilot.press("shift+up")
        await pilot.pause()
        assert scroller.scroll_y < down


@pytest.mark.asyncio
async def test_an_agents_task_has_no_command_to_copy(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build", "--desc", RUNBOOK)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("1")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("Y")
        await pilot.pause()
        assert app.notes[-1].message == "no command for this row"
        await pilot.press("y")
        await pilot.pause()
        assert isinstance(app.screen, ChordMenu)
        assert [chord.key for chord in app.screen.chords] == [*"jkch", "1", "2", "i"]


# Keeping the owner's work flowing on Mine


class BlockingRunner:
    """Runs a request as `actions.run` does, but only once `release` is set."""

    def __init__(self) -> None:
        """Start held."""
        self.release = threading.Event()

    def __call__(self, rt: Runtime, request: actions.Request) -> object:
        """Wait for `release`, then run `request`."""
        assert self.release.wait(timeout=30), "the test never released the action"
        return actions.run(rt, request)


def _flowing(tp: Runner, tmp_path: Path) -> Path:
    """Register api: the owner's One, Two (which frees Build) and Three, and a checkpoint waiting."""
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "One", "--owner", "human")
    tp("--project", "api", "add", "Two", "--owner", "human", "--verify", OK_CMD)
    tp("--project", "api", "add", "Three", "--owner", "human")
    tp("--project", "api", "add", "Build", "--dep", "T-0002")
    tp("--project", "api", "add", "Lint")
    tp("--project", "api", "add", "Review", "--kind", "checkpoint", "--dep", "T-0005")
    return root


def _mine(app: TpApp) -> MineScreen:
    """Return the Mine tab's screen, in front or not."""
    screen = app.get_screen_stack("mine")[0]
    assert isinstance(screen, MineScreen)
    return screen


async def _done(app: TpApp, pilot: Pilot) -> None:
    """Press `d`, confirm, and wait for the action and the re-read."""
    await pilot.press("d")
    await pilot.pause()
    await pilot.press("enter")
    await app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.asyncio
async def test_done_on_mine_advances_and_notes(tp: Runner, tmp_path: Path) -> None:
    root = _flowing(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        assert _task_keys(app) == ["api:T-0002", "api:T-0001", "api:T-0003", "api:C-0001"]
        await pilot.press("down")
        assert mine.cursor_key() == "api:T-0001"
        await _done(app, pilot)
        assert _record(root, "T-0001")["status"] == "done", app.notes
        assert mine.cursor_key() == "api:T-0003"
        assert app.notes[-1].message == "✓ api:T-0001 done"
        await pilot.press("k")
        assert mine.cursor_key() == "api:T-0002"
        await _done(app, pilot)
        assert app.notes[-1].message.startswith("✓")
        assert (
            app.notes[-1].message == "✓ api:T-0002 done · verify passed · freed T-0004 for an agent"
        )
        assert mine.cursor_key() == "api:T-0003"
        await _done(app, pilot)
        # The last of "Yours now" went: no row of the owner's is left to land on, so the cursor
        # rests where the table puts it, never on a heading.
        assert mine.cursor_key() == "api:C-0001"


@pytest.mark.asyncio
async def test_done_on_the_last_row_lands_on_the_one_above(tp: Runner, tmp_path: Path) -> None:
    _flowing(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        await pilot.press("down", "down")
        assert mine.cursor_key() == "api:T-0003"
        await _done(app, pilot)
        assert mine.cursor_key() == "api:T-0001"


@pytest.mark.asyncio
async def test_note_on_mine_does_not_advance(tp: Runner, tmp_path: Path) -> None:
    root = _flowing(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        await pilot.press("down")
        await pilot.press("N")
        await pilot.pause()
        await pilot.press("o", "k", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0001")["notes"], app.notes
        assert mine.cursor_key() == "api:T-0001"
        assert app.notes[-1].message == "✓ api:T-0001 noted"


@pytest.mark.asyncio
async def test_done_on_project_tab_does_not_advance(tp: Runner, tmp_path: Path) -> None:
    root = _flowing(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        await pilot.press("down")
        mine_row = mine.list_table.cursor_row
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("v", "a")
        await pilot.pause()
        project = app.screen
        assert isinstance(project, ProjectScreen)
        assert project.cursor_key() == "api:T-0001"
        await _done(app, pilot)
        assert _record(root, "T-0001")["status"] == "done", app.notes
        assert project.cursor_key() == "api:T-0001"
        assert app.notes[-1].message == "✓ api:T-0001 done"
        assert mine.wanted is None
        assert mine.list_table.cursor_row == mine_row


@pytest.mark.asyncio
async def test_no_advance_after_switching_away(tp: Runner, tmp_path: Path) -> None:
    root = _flowing(tp, tmp_path)
    runner = BlockingRunner()
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    app = TpApp(snapshot, registry, start=MINE, runner=runner)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        await pilot.press("down")
        mine_row = mine.list_table.cursor_row
        await pilot.press("d")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("1")
        await pilot.pause()
        assert app.current_mode == "projects"
        runner.release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0001")["status"] == "done", app.notes
        assert app.notes[-1].message == "✓ api:T-0001 done"
        assert app.current_mode == "projects"
        assert mine.wanted is None
        assert mine.list_table.cursor_row == mine_row


@pytest.mark.asyncio
async def test_no_advance_after_moving_off_the_acted_row(tp: Runner, tmp_path: Path) -> None:
    root = _flowing(tp, tmp_path)
    runner = BlockingRunner()
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    app = TpApp(snapshot, registry, start=MINE, runner=runner)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        assert _task_keys(app) == ["api:T-0002", "api:T-0001", "api:T-0003", "api:C-0001"]
        await pilot.press("d")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("j", "j")
        await pilot.pause()
        assert mine.cursor_key() == "api:T-0003"
        runner.release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _record(root, "T-0002")["status"] == "done", app.notes
        assert app.notes[-1].message.startswith("✓ api:T-0002 done")
        assert mine.cursor_key() == "api:T-0003"


async def _brackets(pilot: Pilot, screen: ListScreen, expected: list[str]) -> None:
    """Press `]` once per expected key, then `[` once, checking where the cursor lands."""
    for key in expected:
        await pilot.press("right_square_bracket")
        assert screen.cursor_key() == key
    await pilot.press("left_square_bracket")
    assert screen.cursor_key() == expected[-2]


@pytest.mark.asyncio
async def test_brackets_move_to_next_of_yours_and_wrap(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "One", "--owner", "human")
    tp("--project", "api", "add", "Two", "--owner", "human")
    tp("--project", "api", "add", "Held", "--owner", "human")
    tp("--project", "api", "block", "T-0003", "--reason", "vendor")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        assert _task_keys(app) == ["api:T-0001", "api:T-0002", "api:T-0003"]
        assert mine.cursor_key() == "api:T-0001"
        # Mine stops on "Yours now" only, never on Coming up's T-0003.
        await _brackets(pilot, mine, ["api:T-0002", "api:T-0001", "api:T-0002"])
        await pilot.press("k", "enter")
        await pilot.pause()
        project = app.screen
        assert isinstance(project, ProjectScreen)
        assert project.cursor_key() == "api:T-0001"
        # The project tab stops on every open row whose Who is "you".
        await _brackets(pilot, project, ["api:T-0002", "api:T-0003", "api:T-0001"])


@pytest.mark.asyncio
async def test_brackets_answer_on_projects_and_unlock(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path, "api")
    ui_project(tp, tmp_path, "ops")
    ui_project(tp, tmp_path, "web")
    tp("--project", "api", "add", "Stage", "--kind", "milestone")
    tp("--project", "api", "add", "Rotate", "--owner", "human", "--parent", "M-0001")
    tp("--project", "api", "add", "Build", "--parent", "M-0001")
    tp("--project", "api", "add", "Sign", "--owner", "human", "--parent", "M-0001")
    tp("--project", "api", "focus", "M-0001")
    tp("--project", "web", "add", "Deploy", "--owner", "human")
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        projects = app.screen
        assert isinstance(projects, ProjectsScreen)
        assert projects.cursor_key() == "api"
        await _brackets(pilot, projects, ["web", "api", "web"])
        await pilot.press("k", "j", "U")
        await pilot.pause()
        unlock = app.screen
        assert isinstance(unlock, UnlockScreen)
        assert unlock.cursor_key() == "api:M-0001"
        await _brackets(pilot, unlock, ["api:T-0001", "api:T-0003", "api:T-0001"])


@pytest.mark.asyncio
async def test_v_a_on_mine_shows_the_agents_rows(tp: Runner, tmp_path: Path) -> None:
    _flowing(tp, tmp_path)
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert "agents can take: 1 (v a shows them)" in _row_text(app, "#agents")
        await pilot.press("v")
        await pilot.pause()
        assert isinstance(app.screen, ChordMenu)
        await pilot.press("a")
        await pilot.pause()
        assert _task_keys(app)[-1] == "api:T-0005"
        assert "agents can take: 1 (v a hides them)" in _row_text(app, "#agents")
        await pilot.press("2")
        await pilot.pause()
        assert _task_keys(app)[-1] == "api:T-0005"  # the tab keeps its choice
        await pilot.press("v", "a")
        await pilot.pause()
        assert _task_keys(app)[-1] == "api:C-0001"


def _row_text(app: TpApp, key: str) -> str:
    """Return the Mine row `key`'s cells, joined."""
    table = app.screen.query_one("#queue", DataTable)
    return " ".join(str(cell) for cell in table.get_row(key))


@pytest.mark.asyncio
async def test_done_on_narrowed_mine_advances_over_the_rows_shown(
    tp: Runner, tmp_path: Path
) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Renew the key", "--owner", "human")
    tp("--project", "api", "add", "Other", "--owner", "human")
    tp("--project", "api", "add", "Renew the cert", "--owner", "human")
    tp("--project", "api", "add", "Build")
    tp("--project", "api", "add", "Renew review", "--kind", "checkpoint", "--dep", "T-0004")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        mine = _mine(app)
        await pilot.press("slash", *"renew", "enter")
        await pilot.pause()
        assert _task_keys(app) == ["api:T-0001", "api:T-0003", "api:C-0001"]
        await pilot.press("down")
        assert mine.cursor_key() == "api:T-0003"
        await _done(app, pilot)
        assert _record(root, "T-0003")["status"] == "done", app.notes
        # The last row of "Yours now" shown went: the cursor lands on the shown row above it,
        # never where the hidden T-0002 would take its place unnarrowed.
        assert mine.cursor_key() == "api:T-0001"
        assert mine.find_bar.value == "renew"
        assert _task_keys(app) == ["api:T-0001", "api:C-0001"]
        await _done(app, pilot)
        # No row of "Yours now" is left shown, so the cursor lands on the first row shown.
        assert mine.cursor_key() == "api:C-0001"
        assert mine.find_bar.value == "renew"
        assert _task_keys(app) == ["api:C-0001"]


@pytest.mark.asyncio
async def test_a_click_on_d_done_asks_to_mark_it_done(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        row = app.screen.query_one(".detail-row", Static)
        line = str(row.render())
        await pilot.click(row, offset=(line.index(" d ") + 1, 0))
        await pilot.pause()
        assert isinstance(app.screen, Confirm)


@pytest.mark.asyncio
async def test_ctrl_f_finds_and_f5_reloads(tp: Runner, tmp_path: Path) -> None:
    """The Windows reflexes for find and refresh do what / and r do."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        await pilot.pause()
        assert isinstance(app.focused, FindBar)
        await pilot.press("escape")
        tp("--project", "api", "add", "Second", "--owner", "human")
        await pilot.press("f5")
        await pilot.pause()
        table = app.screen.query_one("#queue", DataTable)
        assert table.row_count >= 3


@pytest.mark.asyncio
async def test_the_palette_lists_tp_actions_and_runs_one(tp: Runner, tmp_path: Path) -> None:
    """A VS Code user's Ctrl+P finds "Mark done" by typing and runs it."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        titles = [command.title for command in app.get_system_commands(app.screen)]
        assert "Theme" in titles
        done_title = next(entry.title for entry in palette_entries() if entry.action == "done")
        assert done_title in titles
        await pilot.press("ctrl+p")
        await pilot.pause()
        await pilot.press(*done_title)
        await pilot.pause(0.5)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, Confirm)


def _near(colour: RichColor | None, wanted: ColorTriplet | None) -> bool:
    """Return whether `colour` is `wanted`, give or take Textual's rounding."""
    if colour is None or colour.triplet is None or wanted is None:
        return False
    return all(abs(got - want) <= 2 for got, want in zip(colour.triplet, wanted, strict=True))


def _segment(widget: Static, text: str) -> Segment:
    """Return the first segment of `widget`'s first line whose text is `text`."""
    strip = widget.render_lines(widget.region.reset_offset)[0]
    return next(segment for segment in strip if segment.text == text)


@pytest.mark.asyncio
async def test_pills_and_chips_keep_their_theme_colours(tp: Runner, tmp_path: Path) -> None:
    """The shown tab's cap and each key are in the accent colour; labels muted; nothing underlined."""
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        accent = Color.parse(app.current_theme.accent or "").rich_color.triplet
        cap = _segment(app.screen.query_one(TabBar), " 2 ")
        row = app.screen.query_one(".detail-row", Static)
        key, label = _segment(row, " d "), _segment(row, " done")
        assert cap.style is not None
        assert key.style is not None
        assert label.style is not None
        assert _near(cap.style.bgcolor, accent)
        assert _near(key.style.color, accent)
        assert label.style.color != key.style.color
        assert not any(segment.style.underline for segment in (cap, key, label) if segment.style)
