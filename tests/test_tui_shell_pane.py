"""`tp ui` under tmux: a shell pane beside the TUI, blocks sent to it, opened in a runbook's folder."""

from pathlib import Path

import pytest

from taskplan.launching import Launch
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.start import MINE
from taskplan.tui.widgets import Choice
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 30)
TMUX = {"TMUX": "tmux-socket,1,0", "SHELL": "/bin/zsh"}


class PaneStarter:
    """Stands in for `launching.start`: records each launch; a tmux split prints pane `%7`."""

    def __init__(self) -> None:
        """Start with nothing started."""
        self.started: list[tuple[Launch, Path]] = []

    def __call__(self, launch: Launch, cwd: Path) -> str | None:
        """Record `launch`; return a pane id for a split."""
        self.started.append((launch, cwd))
        return "%7" if launch.reports_pane else None


def _app(starter: PaneStarter, environ: dict[str, str]) -> TpApp:
    """Return the app with `environ` and `starter`, its timer off."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, environ=environ, starter=starter, poll_seconds=0)


@pytest.mark.asyncio
async def test_t_under_tmux_remembers_the_pane_it_split(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    assert tp("--project", "api", "add", "Rotate", "--owner", "human").code == 0
    starter = PaneStarter()
    app = _app(starter, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        launch, cwd = starter.started[0]
        assert launch.argv[:2] == ["tmux", "split-window"]
        assert cwd == root
        assert app.shell_panes == {"api": "%7"}
        assert any("tmux pane %7" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_a_c_under_tmux_still_opens_a_window(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    assert tp("--project", "api", "add", "Rotate", "--owner", "human").code == 0
    starter = PaneStarter()
    app = _app(starter, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("A", "c")
        await pilot.pause()
        assert starter.started[0][0].argv[:2] == ["tmux", "new-window"]
        assert app.shell_panes == {}


# Sending a block with s

RUNBOOK = "### Steps\n\n1. Check:\n\n   ```bash\n   git status\n   git log -1\n   ```\n"


class FakeTmux:
    """Stands in for `tmux.run_tmux`: records each command and its input; panes in `alive` exist."""

    def __init__(self, alive: set[str]) -> None:
        """Know which panes exist."""
        self.alive = alive
        self.calls: list[tuple[list[str], str]] = []

    def __call__(self, argv: list[str], stdin: str) -> int:
        """Record the call; fail a display of a pane that is gone."""
        self.calls.append((argv, stdin))
        if argv[1] == "display-message" and argv[4] not in self.alive:
            return 1
        return 0


def _send_app(tmux: FakeTmux, environ: dict[str, str]) -> TpApp:
    """Return the app with a pane starter and `tmux`, its timer off."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(
        snapshot,
        registry,
        start=MINE,
        environ=environ,
        starter=PaneStarter(),
        poll_seconds=0,
        tmux=tmux,
    )


def _add_runbook(tp: Runner) -> None:
    """Add a task of the owner's with one two-line code block."""
    assert tp("--project", "api", "add", "Check", "--owner", "human", "--desc", RUNBOOK).code == 0


@pytest.mark.asyncio
async def test_s_pastes_the_block_into_the_pane_without_enter(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_runbook(tp)
    tmux = FakeTmux({"%7"})
    app = _send_app(tmux, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        await pilot.press("s", "1")
        await pilot.pause()
    commands = [argv[1] for argv, _ in tmux.calls]
    assert commands == ["display-message", "load-buffer", "paste-buffer"]
    load, paste = tmux.calls[1], tmux.calls[2]
    assert load[1] == "git status\ngit log -1"
    assert paste[0] == ["tmux", "paste-buffer", "-p", "-d", "-b", "tp-send", "-t", "%7"]
    assert not any("Enter" in argv or "send-keys" in argv for argv, _ in tmux.calls)
    assert any("sent block 1 to pane %7" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_s_with_no_pane_says_to_press_t(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_runbook(tp)
    tmux = FakeTmux(set())
    app = _send_app(tmux, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("s", "1")
        await pilot.pause()
    assert tmux.calls == []
    assert any("t opens one" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_s_after_the_pane_closed_forgets_it(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_runbook(tp)
    tmux = FakeTmux(set())
    app = _send_app(tmux, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        await pilot.press("s", "1")
        await pilot.pause()
        assert app.shell_panes == {}
    assert [argv[1] for argv, _ in tmux.calls] == ["display-message"]
    assert any("t opens one" in note.message for note in app.notes)


@pytest.mark.asyncio
async def test_s_off_tmux_says_to_copy_instead(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _add_runbook(tp)
    tmux = FakeTmux({"%7"})
    app = _send_app(tmux, {"SHELL": "/bin/zsh"})
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("s", "1")
        await pilot.pause()
    assert tmux.calls == []
    assert any("c 1 copies it" in note.message for note in app.notes)


# Opening the shell in a folder the runbook names


@pytest.mark.asyncio
async def test_t_offers_the_folders_the_runbook_names(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    folder = tmp_path / "estate"
    folder.mkdir()
    desc = f"### Steps\n\n1. In `{folder}`, run the refresh.\n"
    assert tp("--project", "api", "add", "Refresh", "--owner", "human", "--desc", desc).code == 0
    starter = PaneStarter()
    app = _app(starter, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        assert isinstance(app.screen, Choice)
        await pilot.press("down", "enter")
        await pilot.pause()
    launch, cwd = starter.started[0]
    assert cwd == folder
    assert launch.argv[launch.argv.index("-c") + 1] == str(folder)
    del root


@pytest.mark.asyncio
async def test_t_with_no_folders_opens_at_the_root_without_asking(
    tp: Runner, tmp_path: Path
) -> None:
    root = ui_project(tp, tmp_path)
    desc = "### Steps\n\n1. Read https://example.com/a/b and /no/such/dir first.\n"
    assert tp("--project", "api", "add", "Read", "--owner", "human", "--desc", desc).code == 0
    starter = PaneStarter()
    app = _app(starter, TMUX)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("t")
        await pilot.pause()
        assert not isinstance(app.screen, Choice)
    assert starter.started[0][1] == root
