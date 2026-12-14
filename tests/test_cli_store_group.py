"""`tp store` groups the store's upkeep; the old names are aliases, and `tp merge-file` stays."""

from pathlib import Path

import pytest
from typer.main import get_group

from taskplan.aliases import Move, moves
from taskplan.cli import app
from taskplan.merge_install import DRIVER_COMMAND
from tests.helpers import OK_CMD, Runner

STORE_MOVES = [
    Move("check", "store check"),
    Move("log", "store log"),
    Move("stats", "store stats"),
    Move("features", "store features"),
    Move("preflight", "store preflight"),
    Move("renumber", "store renumber"),
    Move("scrub-output", "store scrub-output"),
    Move("export", "store export"),
    Move("import", "store import"),
]


def test_the_old_names_are_aliases_of_the_store_group() -> None:
    found = moves(get_group(app))
    for move in STORE_MOVES:
        assert move in found


@pytest.mark.parametrize(
    "args",
    [
        ("check",),
        ("log",),
        ("stats",),
        ("features",),
        ("scrub-output",),
        ("export", "board"),
        ("export", "plan"),
    ],
)
def test_an_old_name_prints_what_its_store_form_prints(
    args: tuple[str, ...], tp: Runner, store_root: Path
) -> None:
    del store_root
    tp("add", "Write the parser", "--verify", OK_CMD)
    new = tp("--json", "store", *args)
    old = tp("--json", *args)
    assert old.out == new.out
    assert old.code == new.code == 0
    assert f"tp {args[0]} is now tp store {args[0]}" in old.err


def test_the_store_forms_of_preflight_renumber_and_import_run(tp: Runner) -> None:
    for args in (("preflight",), ("renumber",), ("import", "markdown")):
        assert tp("store", *args, "--help").code == 0


def test_tp_merge_file_stays_hidden_and_silent_for_good(tp: Runner) -> None:
    # tp init writes `tp merge-file` into every clone's git config as the .plan/ merge driver, and
    # git runs it on every merge: a clone nobody re-ran tp init in would break if the name went.
    assert DRIVER_COMMAND == "tp merge-file"
    assert "merge-file" not in [move.old for move in moves(get_group(app))]
    shown = tp("--help").out
    assert "merge-file" not in shown
    result = tp("merge-file", "--help")
    assert result.code == 0
    assert result.err == ""


def test_a_bare_tp_store_prints_the_group_help(tp: Runner) -> None:
    result = tp("store")
    assert result.code == 0
    for name in ("check", "log", "stats", "features", "renumber", "export", "import"):
        assert name in result.err
