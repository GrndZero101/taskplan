"""`board_file`: the board (such as TODO.md) re-rendered after every change to the store."""

from pathlib import Path

import pytest

from taskplan.board_sync import BoardSync, board_sync, write_if_changed
from taskplan.render.markdown import ExportOptions, NotesMode
from tests.helpers import OK_CMD, Runner

# Passes only when TODO.md already shows T-0001 as doing: the start `--force-start` wrote before
# the verify command ran must have reached the board too.
BOARD_SHOWS_DOING = (
    "import pathlib; "
    "board = pathlib.Path('TODO.md').read_text(encoding='utf-8'); "
    "raise SystemExit(0 if 'T-0001 Work — **doing**' in board else 1)"
)


def _configure(root: Path, *lines: str) -> None:
    """Append `lines` to the store's config.toml."""
    config = root / ".plan" / "config.toml"
    existing = config.read_text(encoding="utf-8")
    config.write_text(existing + "".join(f"{line}\n" for line in lines), encoding="utf-8")


def _exported(tp: Runner) -> str:
    """Return what `tp store export board` renders for the same settings."""
    return tp("export", "board", "--no-timestamp", "--no-notes").out


def test_every_change_rewrites_the_board(tp: Runner, store_root: Path) -> None:
    _configure(store_root, 'board_file = "TODO.md"', 'board_notes = "none"')
    board = store_root / "TODO.md"
    tp("add", "Work", "--verify", OK_CMD)
    assert board.read_text(encoding="utf-8") == _exported(tp)
    tp("start", "T-0001")
    tp("note", "T-0001", "hidden with board_notes = none")
    tp("done", "T-0001")
    text = board.read_text(encoding="utf-8")
    assert text == _exported(tp)
    assert "- [x] T-0001 Work" in text
    assert "Exported" not in text, "no timestamp, so an unchanged store leaves no diff"


def test_the_board_is_current_while_verify_runs(tp: Runner, store_root: Path) -> None:
    _configure(store_root, 'board_file = "TODO.md"')
    tp("add", "Work", "--verify", BOARD_SHOWS_DOING)
    assert tp("--json", "done", "T-0001", "--force-start").data["status"] == "done"


def test_no_board_file_writes_nothing(tp: Runner, store_root: Path) -> None:
    tp("add", "Work")
    assert not (store_root / "TODO.md").exists()
    assert board_sync(store_root, "", "last") is None


def test_a_board_that_cannot_be_written_does_not_fail_the_command(
    tp: Runner, store_root: Path
) -> None:
    (store_root / "TODO.md").mkdir()
    _configure(store_root, 'board_file = "TODO.md"')
    result = tp("--json", "add", "Work")
    assert result.data["id"] == "T-0001"
    assert "could not update the board file" in result.err
    assert tp("--json", "show", "T-0001").data["title"] == "Work"


def test_write_if_changed_leaves_an_identical_file_alone(tmp_path: Path) -> None:
    path = tmp_path / "board.md"
    assert write_if_changed(path, "same\n") is True
    before = path.stat().st_mtime_ns
    assert write_if_changed(path, "same\n") is False
    assert path.stat().st_mtime_ns == before


def test_board_sync_resolves_the_path_from_the_root(tmp_path: Path) -> None:
    expected = BoardSync(
        path=tmp_path / "docs" / "TODO.md",
        options=ExportOptions(project=tmp_path.name, notes=NotesMode.all),
    )
    assert board_sync(tmp_path, "docs/TODO.md", "all") == expected


def test_an_unknown_notes_mode_is_a_settings_error(tp: Runner, store_root: Path) -> None:
    _configure(store_root, 'board_notes = "some"')
    result = tp("--json", "status")
    assert result.code == 1
    assert "board_notes" in result.error["message"]


@pytest.mark.parametrize("notes", ["all", "last", "none"])
def test_every_notes_mode_is_accepted(tp: Runner, store_root: Path, notes: str) -> None:
    _configure(store_root, 'board_file = "TODO.md"', f'board_notes = "{notes}"')
    tp("add", "Work")
    tp("note", "T-0001", "a note")
    shown = "a note" in (store_root / "TODO.md").read_text(encoding="utf-8")
    assert shown is (notes != "none")
