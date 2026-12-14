"""`tp ui`: refuses without the extra, else loads every project and runs the screen."""

from pathlib import Path

import pytest

from taskplan.commands import ui
from taskplan.registry import Registry
from taskplan.tui.data import Snapshot
from tests.helpers import Runner


def _none(name: str) -> None:
    """Find no module, whatever `name` is."""
    del name


class ScreenRecorder:
    """Stands in for `run_screen`, keeping each snapshot it was given."""

    def __init__(self) -> None:
        """Start with nothing seen."""
        self.seen: list[Snapshot] = []

    def __call__(self, snapshot: Snapshot, registry: Registry, start: object, note: object) -> None:
        """Record `snapshot`."""
        del registry, start, note
        self.seen.append(snapshot)


def test_textual_missing_names_the_fix() -> None:
    error = ui.textual_missing(find=_none)
    assert error is not None
    assert error.code == "E_USAGE"
    assert "taskplan[tui]" in str(error.hint)


def test_textual_present_is_fine() -> None:
    assert ui.textual_missing() is None


def test_ui_runs_screen(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "work" / "api"
    root.mkdir(parents=True)
    assert tp("init", "--root", str(root), "--register", "api", "--json").code == 0
    recorder = ScreenRecorder()
    monkeypatch.setattr(ui, "run_screen", recorder)
    assert tp("ui").code == 0
    assert list(recorder.seen[0].projects) == ["api"]
