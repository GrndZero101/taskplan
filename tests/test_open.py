"""`tp task open`: launch a terminal, a browser or claude on a task, or print what would run."""

from pathlib import Path

import pytest

from taskplan.actions import Open
from taskplan.launching import Target, shell_for
from tests.helpers import Runner

# Both shells set, so the window runs a known one on any OS: `shell_for` picks per platform.
SHELLS = {"SHELL": "/bin/zsh", "COMSPEC": "C:\\Windows\\cmd.exe"}


@pytest.fixture
def api_root(tp: Runner, tmp_path: Path) -> Path:
    """Return a registered project `api` with one task linking to its docs."""
    root = tmp_path / "elsewhere" / "api"
    root.mkdir(parents=True)
    assert tp("init", "--root", str(root), "--register", "api", "--json").code == 0
    desc = "Read [the runbook](https://docs.example/run) first."
    added = tp("--project", "api", "add", "Rotate", "--desc", desc, "--json")
    assert added.code == 0, added.err
    return root


def test_print_names_the_tmux_split(
    tp: Runner, api_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMUX", "tmux-socket,1,0")
    for name, value in SHELLS.items():
        monkeypatch.setenv(name, value)
    result = tp("--json", "open", "api:T-0001", "--terminal", "--print")
    assert result.code == 0, result.err
    assert result.data == {
        "argv": [
            "tmux",
            "split-window",
            "-h",
            "-P",
            "-F",
            "#{pane_id}",
            "-c",
            str(api_root),
            shell_for(SHELLS),
        ],
        "inline": False,
        "url": None,
    }


def test_print_names_the_link(tp: Runner, api_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    del api_root
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    result = tp("--json", "open", "api:T-0001", "--browser", "--print")
    assert result.data["url"] == "https://docs.example/run"


def test_one_target_only(tp: Runner, api_root: Path) -> None:
    del api_root
    result = tp("--json", "open", "api:T-0001", "--terminal", "--claude")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_no_target_refused(tp: Runner, api_root: Path) -> None:
    del api_root
    assert tp("--json", "open", "api:T-0001").error["code"] == "E_USAGE"


def test_open_argv() -> None:
    assert Open("api", "T-0001", Target.claude).argv() == ["task", "open", "api:T-0001", "--claude"]
    browser = Open("api", "T-0001", Target.browser, link=2).argv()
    assert browser == ["task", "open", "api:T-0001", "--browser", "--link", "2"]


def test_dir_starts_the_shell_there(
    tp: Runner, api_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del api_root
    monkeypatch.setenv("TMUX", "tmux-socket,1,0")
    for name, value in SHELLS.items():
        monkeypatch.setenv(name, value)
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    result = tp("--json", "open", "api:T-0001", "--terminal", "--dir", str(elsewhere), "--print")
    assert result.code == 0, result.err
    argv = result.data["argv"]
    assert argv[argv.index("-c") + 1] == str(elsewhere)


def test_dir_that_is_not_a_directory_is_refused(tp: Runner, api_root: Path, tmp_path: Path) -> None:
    del api_root
    missing = tmp_path / "missing"
    result = tp("--json", "open", "api:T-0001", "--terminal", "--dir", str(missing), "--print")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "--dir" in result.error["details"]["hint"]


def test_open_request_names_its_dir() -> None:
    request = Open("api", "T-0001", Target.terminal, directory=Path("/srv/app"))
    assert request.argv() == [
        "task",
        "open",
        "api:T-0001",
        "--terminal",
        "--dir",
        str(Path("/srv/app")),
    ]
