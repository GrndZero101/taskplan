"""Launching a terminal, a browser or claude on a task: which command, never a shell string."""

from pathlib import Path

import pytest

from taskplan.errors import TpError
from taskplan.launching import (
    Launch,
    LaunchError,
    Target,
    has_display,
    plan_launch,
    runbook_dirs,
    shell_for,
    start,
    task_links,
)
from taskplan.registry import Launch as LaunchTable

ROOT = Path("/work/api")


def _plan(  # noqa: PLR0913
    target: Target,
    *,
    links: list[str] | None = None,
    link: int = 1,
    launch: LaunchTable | None = None,
    environ: dict[str, str] | None = None,
    display: bool = True,
    platform: str = "linux",
) -> Launch:
    """Return the launch for `target` on task p:T-0001."""
    return plan_launch(
        target,
        root=ROOT,
        qualified="p:T-0001",
        bare="T-0001",
        links=links or [],
        link=link,
        launch=launch,
        environ={"SHELL": "/bin/zsh"} if environ is None else environ,
        display=display,
        platform=platform,
    )


def test_launcher_wins_over_tmux() -> None:
    table = LaunchTable(terminal=["wezterm", "start", "--cwd", "{cwd}", "--"])
    found = _plan(Target.terminal, launch=table, environ={"SHELL": "/bin/zsh", "TMUX": "x"})
    assert found == Launch(["wezterm", "start", "--cwd", str(ROOT), "--", "/bin/zsh"], inline=False)


def test_cwd_is_substituted_only_as_a_whole_element() -> None:
    table = LaunchTable(terminal=["term", "--dir={cwd}", "{cwd}"])
    found = _plan(Target.terminal, launch=table)
    assert found.argv == ["term", "--dir={cwd}", str(ROOT), "/bin/zsh"]


def test_tmux_splits_a_pane_beside_this_one() -> None:
    found = _plan(Target.terminal, environ={"SHELL": "/bin/zsh", "TMUX": "tmux-socket,1,0"})
    argv = ["tmux", "split-window", "-h", "-P", "-F", "#{pane_id}", "-c", str(ROOT), "/bin/zsh"]
    assert found == Launch(argv, inline=False, reports_pane=True)


class PaneCapture:
    """Stands in for `capture_output`: records each run and prints pane `%12`."""

    def __init__(self) -> None:
        """Start with nothing run."""
        self.seen: list[tuple[list[str], Path]] = []

    def __call__(self, argv: list[str], cwd: Path) -> str:
        """Record the run and print a pane id."""
        self.seen.append((argv, cwd))
        return "%12"


def test_start_returns_the_pane_a_split_printed() -> None:
    launch = Launch(["tmux", "split-window"], inline=False, reports_pane=True)
    capture = PaneCapture()
    assert start(launch, ROOT, capture=capture) == "%12"
    assert capture.seen == [(["tmux", "split-window"], ROOT)]


def test_without_launcher_or_tmux_it_runs_inline() -> None:
    assert _plan(Target.terminal) == Launch(["/bin/zsh"], inline=True)


def test_windows_shell_comes_from_comspec() -> None:
    found = _plan(Target.terminal, environ={"COMSPEC": "C:\\Windows\\cmd.exe"}, platform="win32")
    assert found.argv == ["C:\\Windows\\cmd.exe"]


def test_claude_prompt_names_the_id_only() -> None:
    found = _plan(Target.claude, environ={"TMUX": "x"})
    prompt = "Work on p:T-0001. Run `tp task show T-0001` first."
    assert found.argv == ["tmux", "new-window", "-c", str(ROOT), "claude", prompt]


def test_links_filtered_to_http() -> None:
    text = (
        "See [docs](https://h/docs) and [bad](javascript:alert(1)).\n"
        "Also file:///etc/passwd, http://h/x;rm -rf ~ and https://h/docs again."
    )
    assert task_links(text) == ["https://h/docs", "http://h/x;rm"]


def test_browser_launcher_gets_the_url_as_one_element() -> None:
    table = LaunchTable(browser=["firefox", "--new-tab"])
    found = _plan(Target.browser, launch=table, links=["https://h/a", "https://h/b"], link=2)
    assert found == Launch(["firefox", "--new-tab", "https://h/b"], inline=False)


def test_browser_with_display_uses_webbrowser() -> None:
    found = _plan(Target.browser, links=["https://h/a"])
    assert found == Launch([], inline=False, url="https://h/a", use_webbrowser=True)


def test_browser_without_display_hands_back_the_url() -> None:
    found = _plan(Target.browser, links=["https://h/a"], display=False)
    assert found == Launch([], inline=False, url="https://h/a")


def test_no_link_refused() -> None:
    with pytest.raises(TpError) as raised:
        _plan(Target.browser)
    assert raised.value.code == "E_USAGE"


def test_link_out_of_range_refused() -> None:
    with pytest.raises(TpError) as raised:
        _plan(Target.browser, links=["https://h/a"], link=3)
    assert "has 1 link" in raised.value.message


@pytest.mark.parametrize(
    ("environ", "platform", "expected"),
    [
        ({}, "win32", True),
        ({}, "darwin", True),
        ({}, "linux", False),
        ({"DISPLAY": ":0"}, "linux", True),
        ({"WAYLAND_DISPLAY": "wayland-0"}, "linux", True),
    ],
)
def test_has_display(environ: dict[str, str], platform: str, *, expected: bool) -> None:
    assert has_display(environ, platform) is expected


def test_windows_prefers_comspec_over_shell() -> None:
    environ = {"SHELL": "/usr/bin/bash", "COMSPEC": "C:\\Windows\\cmd.exe"}
    assert shell_for(environ, "win32") == "C:\\Windows\\cmd.exe"
    assert shell_for(environ, "linux") == "/usr/bin/bash"


def test_start_reports_a_missing_program() -> None:
    with pytest.raises(LaunchError) as raised:
        start(Launch(["no-such-program-xyz"], inline=False), Path.cwd())
    assert raised.value.code == "E_USAGE"
    assert "no-such-program-xyz" in raised.value.message


def test_runbook_dirs_finds_absolute_dirs_in_order_once() -> None:
    text = (
        "Work in `/srv/app` then /srv/data, and /srv/app again; read "
        "https://example.com/srv/app and /etc/hosts, not ./rel or srv/app."
    )
    dirs = {Path("/srv/app"), Path("/srv/data")}
    assert runbook_dirs(text, is_dir=dirs.__contains__) == [Path("/srv/app"), Path("/srv/data")]


def test_runbook_dirs_finds_windows_drive_paths() -> None:
    text = "Build in C:\\work\\app, then D:/data."
    dirs = {Path("C:\\work\\app"), Path("D:/data")}
    assert runbook_dirs(text, is_dir=dirs.__contains__) == [Path("C:\\work\\app"), Path("D:/data")]


def test_runbook_dirs_keeps_only_existing_directories(tmp_path: Path) -> None:
    there = tmp_path / "there"
    there.mkdir()
    text = f"cd {there} then {tmp_path / 'gone'}"
    assert runbook_dirs(text) == [there]
