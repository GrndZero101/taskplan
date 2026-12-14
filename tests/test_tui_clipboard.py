"""Copying in `tp ui` reaches the system clipboard through its own command, beside OSC 52."""

import subprocess
from functools import partial
from pathlib import Path

import pytest
from textual.selection import Selection

from taskplan.tui.app import TpApp
from taskplan.tui.clipboard import (
    COPY_TIMEOUT_SECONDS,
    Which,
    clipboard_command,
    copy_with,
    system_copier,
)
from taskplan.tui.data import load_snapshot
from taskplan.tui.detail_panel import DetailPanel
from taskplan.tui.start import MINE
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
INSTALLED = {"wl-copy": "/usr/bin/wl-copy", "xclip": "/usr/bin/xclip", "pbcopy": "/usr/bin/pbcopy"}


def _which(*names: str) -> Which:
    """Return a `which` that finds only `names`, at their path in INSTALLED or /usr/bin."""
    found = {name: INSTALLED.get(name, f"/usr/bin/{name}") for name in names}
    return found.get


def _record(
    calls: list[tuple[list[str], dict[str, object]]], command: list[str], **options: object
) -> None:
    """Stand in for `subprocess.run`: keep the command and its options in `calls`."""
    calls.append((command, options))


def _fail(error: Exception, command: list[str], **options: object) -> None:
    """Stand in for `subprocess.run`: raise `error` whatever is run."""
    del command, options
    raise error


def test_macos_uses_pbcopy() -> None:
    assert clipboard_command("darwin", {}, _which("pbcopy")) == ["/usr/bin/pbcopy"]


def test_windows_relies_on_osc_52() -> None:
    assert clipboard_command("win32", {"DISPLAY": ":0"}, _which("xclip")) is None


def test_wayland_prefers_wl_copy() -> None:
    environ = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    assert clipboard_command("linux", environ, _which("wl-copy", "xclip")) == ["/usr/bin/wl-copy"]


def test_wayland_without_wl_copy_falls_back_to_xclip() -> None:
    environ = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    command = clipboard_command("linux", environ, _which("xclip"))
    assert command == ["/usr/bin/xclip", "-selection", "clipboard"]


def test_x_without_xclip_uses_xsel() -> None:
    command = clipboard_command("linux", {"DISPLAY": ":0"}, _which("xsel"))
    assert command == ["/usr/bin/xsel", "--clipboard", "--input"]


def test_no_display_or_no_tool_means_no_command() -> None:
    assert clipboard_command("linux", {}, _which("xclip", "wl-copy")) is None
    assert clipboard_command("linux", {"DISPLAY": ":0"}, _which()) is None
    assert clipboard_command("darwin", {}, _which()) is None


def test_copy_with_pipes_the_text_as_utf8() -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []
    copy_with(
        ["/usr/bin/xclip", "-selection", "clipboard"], "naïve → copy", partial(_record, calls)
    )
    assert len(calls) == 1
    command, options = calls[0]
    assert command == ["/usr/bin/xclip", "-selection", "clipboard"]
    assert options["input"] == "naïve → copy".encode()
    assert options["timeout"] == COPY_TIMEOUT_SECONDS
    assert options["check"] is True


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("xclip"),
        subprocess.CalledProcessError(1, "xclip"),
        subprocess.TimeoutExpired("xclip", COPY_TIMEOUT_SECONDS),
    ],
)
def test_a_failed_copy_is_logged_not_raised(error: Exception) -> None:
    copy_with(["/usr/bin/xclip"], "text", partial(_fail, error))


def test_no_command_means_no_copier() -> None:
    assert system_copier(None) is None
    assert system_copier(["/usr/bin/pbcopy"]) is not None


def _app(copied: list[str]) -> TpApp:
    """Return the app over every registered project, copying into `copied`."""
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    return TpApp(snapshot, registry, start=MINE, poll_seconds=0, copier=copied.append)


@pytest.mark.asyncio
async def test_a_copy_chord_reaches_the_copier(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate", "--owner", "human")
    copied: list[str] = []
    app = _app(copied)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("c")
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        assert app.clipboard == "api:T-0001"
        assert copied == ["api:T-0001"]


@pytest.mark.asyncio
async def test_a_selection_copied_with_ctrl_c_reaches_the_copier(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Rotate the keys", "--owner", "human")
    copied: list[str] = []
    app = _app(copied)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        title = app.screen.query_one("#detail", DetailPanel).title_line
        app.screen.selections = {title: Selection(None, None)}
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert len(copied) == 1
        assert "Rotate the keys" in copied[0]
