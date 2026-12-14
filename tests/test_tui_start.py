"""Where `tp ui` opens: the `[ui] start` setting, the working directory's project, and Escape."""

import os
from pathlib import Path

import pytest

from taskplan.commands import ui
from taskplan.errors import TpError
from taskplan.registry import REGISTRY_ENV_VAR, Registry, dump_registry, load_registry
from taskplan.tui.app import TpApp
from taskplan.tui.data import Snapshot, load_snapshot
from taskplan.tui.history import Step
from taskplan.tui.keys import Tab
from taskplan.tui.project_screen import ProjectScreen
from taskplan.tui.start import MINE, PROJECTS, chosen_start, start_setting, start_steps
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
API_HERE = (Step(Tab.projects), Step(Tab.project, "api"))


class StartRecorder:
    """Stands in for `run_screen`, keeping the snapshot and start steps it was given."""

    def __init__(self) -> None:
        """Start with nothing seen."""
        self.snapshots: list[Snapshot] = []
        self.starts: list[tuple[Step, ...]] = []
        self.notes: list[str | None] = []

    def __call__(
        self, snapshot: Snapshot, registry: Registry, start: tuple[Step, ...], note: str | None
    ) -> None:
        """Record `snapshot`, `start` and `note`."""
        del registry
        self.snapshots.append(snapshot)
        self.starts.append(tuple(start))
        self.notes.append(note)


def _set_start(value: str) -> None:
    """Set `[ui] start = value` in the tests' registry file, replacing any earlier `[ui]`."""
    file = Path(os.environ[REGISTRY_ENV_VAR])
    text = file.read_text(encoding="utf-8").split("\n[ui]\n")[0]
    file.write_text(f'{text}\n[ui]\nstart = "{value}"\n', encoding="utf-8")


def _steps(cwd: Path, groups: frozenset[str] = frozenset()) -> tuple[Step, ...]:
    """Return where `tp ui` would open from `cwd`, over the asked groups."""
    registry = env_registry()
    choice = chosen_start(None, None, registry, cwd)
    return start_steps(load_snapshot(groups, registry, WaitReader()), choice)


def test_start_defaults_to_here(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    assert start_setting(env_registry()) == "here"


def test_start_setting_is_read_and_written_back(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _set_start("mine")
    registry = env_registry()
    assert start_setting(registry) == "mine"
    assert '[ui]\nstart = "mine"' in dump_registry(registry)


def test_registering_another_project_keeps_the_start_setting(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _set_start("projects")
    ui_project(tp, tmp_path, "ops")
    assert start_setting(env_registry()) == "projects"


def test_an_unknown_start_names_the_allowed_values(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    _set_start("everywhere")
    with pytest.raises(TpError) as caught:
        load_registry(Path(os.environ[REGISTRY_ENV_VAR]))
    assert caught.value.code == "E_REGISTRY"
    for allowed in ("'here'", "'projects'", "'mine'"):
        assert allowed in str(caught.value)


def test_opens_on_the_project_whose_root_is_the_cwd(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    assert _steps(root) == API_HERE


def test_opens_on_the_project_from_a_folder_below_its_root(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    below = root / "src" / "deep"
    below.mkdir(parents=True)
    assert _steps(below) == API_HERE


def test_opens_on_projects_outside_any_store(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert _steps(outside) == PROJECTS


def test_opens_on_projects_when_the_group_filter_leaves_the_project_out(
    tp: Runner, tmp_path: Path
) -> None:
    root = ui_project(tp, tmp_path, group="services")
    ui_project(tp, tmp_path, "ops", group="infra")
    assert _steps(root, frozenset({"infra"})) == PROJECTS


def test_start_projects_and_mine_win_over_the_cwd(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    _set_start("projects")
    assert _steps(root) == PROJECTS
    _set_start("mine")
    assert _steps(root) == MINE


def test_tp_ui_opens_here_and_still_loads_every_project(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ui_project(tp, tmp_path)
    ui_project(tp, tmp_path, "ops")
    recorder = StartRecorder()
    monkeypatch.setattr(ui, "run_screen", recorder)
    monkeypatch.chdir(root)
    assert tp("ui").code == 0
    assert recorder.starts == [API_HERE]
    assert sorted(recorder.snapshots[0].projects) == ["api", "ops"]


@pytest.mark.asyncio
async def test_the_app_opens_on_tab_3_and_escape_goes_to_projects(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    registry = env_registry()
    app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry, start=API_HERE)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert app.current_mode == "project"
        assert isinstance(app.screen, ProjectScreen)
        assert app.screen.subject() == "api"
        await pilot.press("escape")
        await pilot.pause()
        assert app.current_mode == "projects"


def _ui_start(tp: Runner, monkeypatch: pytest.MonkeyPatch, *args: str) -> tuple[Step, ...]:
    """Run `tp ui ARGS` with the screen replaced; return the steps it would open with."""
    recorder = StartRecorder()
    monkeypatch.setattr(ui, "run_screen", recorder)
    assert tp("ui", *args).code == 0
    return recorder.starts[0]


def test_start_flag_wins_over_the_cwd_and_the_setting(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ui_project(tp, tmp_path)
    _set_start("mine")
    monkeypatch.chdir(root)
    assert _ui_start(tp, monkeypatch, "--start", "projects") == PROJECTS
    _set_start("projects")
    assert _ui_start(tp, monkeypatch, "--start", "mine") == MINE
    assert _ui_start(tp, monkeypatch, "--start", "here") == API_HERE


def test_project_flag_opens_on_that_project_from_anywhere(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ui_project(tp, tmp_path)
    ui_project(tp, tmp_path, "ops")
    _set_start("mine")
    assert _ui_start(tp, monkeypatch, "--project", "ops") == (
        Step(Tab.projects),
        Step(Tab.project, "ops"),
    )


def test_project_flag_refuses_an_unregistered_name(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    expected = tp("--json", "--project", "nope", "status")
    result = tp("--json", "--project", "nope", "ui")
    assert result.code == expected.code
    assert result.error["code"] == expected.error["code"]


def test_root_flag_is_still_refused(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    result = tp("--json", "--root", str(root), "ui")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
    assert "--root" in result.error["message"]


def _ui_note(tp: Runner, monkeypatch: pytest.MonkeyPatch, *args: str) -> str | None:
    """Run `tp ui ARGS` with the screen replaced; return the note it would open with."""
    recorder = StartRecorder()
    monkeypatch.setattr(ui, "run_screen", recorder)
    assert tp("ui", *args).code == 0
    assert recorder.starts == [PROJECTS]
    return recorder.notes[0]


def test_an_unregistered_plan_opens_projects_with_the_command_that_registers_it(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ui_project(tp, tmp_path)
    loose = tmp_path / "loose"
    loose.mkdir()
    assert tp("init", "--root", str(loose)).code == 0
    monkeypatch.chdir(loose)
    note = _ui_note(tp, monkeypatch)
    assert note is not None
    assert f'tp projects add loose "{loose}"' in note


def test_a_project_the_group_filter_leaves_out_says_so(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ui_project(tp, tmp_path, group="services")
    ui_project(tp, tmp_path, "ops", group="infra")
    monkeypatch.chdir(root)
    note = _ui_note(tp, monkeypatch, "--group", "infra")
    assert note == "api is in group services, which --group leaves out"


def test_no_note_outside_any_store_or_when_the_project_opens(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ui_project(tp, tmp_path)
    assert _ui_note(tp, monkeypatch) is None
    recorder = StartRecorder()
    monkeypatch.setattr(ui, "run_screen", recorder)
    monkeypatch.chdir(root)
    assert tp("ui").code == 0
    assert recorder.notes == [None]


@pytest.mark.asyncio
async def test_the_start_note_is_shown_and_kept_like_other_notes(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    registry = env_registry()
    snapshot = load_snapshot(frozenset(), registry, WaitReader())
    app = TpApp(snapshot, registry, note="api is in group x, which --group leaves out")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert [note.message for note in app.notes] == [
            "api is in group x, which --group leaves out"
        ]
