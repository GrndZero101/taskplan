"""A moved command keeps its old name as a hidden alias that warns on stderr."""

import sys
from typing import Annotated

import pytest
import typer
from typer.main import get_group

from taskplan.aliases import Move, alias, moves
from taskplan.cli import app
from taskplan.logging_setup import configure_logging
from taskplan.typer_entrypoint import run_app

GREETING_FAILS = 3


def _configure() -> None:
    """Send warnings to the stderr the test captures, as tp's own callback does."""
    configure_logging()


def greet(name: Annotated[str, typer.Argument()]) -> None:
    """Greet someone; a name of `nobody` fails with exit 3."""
    sys.stdout.write(f"hello {name}\n")
    if name == "nobody":
        raise typer.Exit(GREETING_FAILS)


def wave() -> None:
    """Wave, under no group: an alias of it has no grouped form."""


def _toy() -> typer.Typer:
    """Return an app with `hello greet`, and `greet` as its alias, registered as cli.py does."""
    toy = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode=None)
    toy.callback()(_configure)
    hello = typer.Typer(no_args_is_help=True)
    hello.command("greet")(greet)
    toy.add_typer(hello, name="hello")
    alias(toy, "greet")(greet)
    return toy


def _run(toy: typer.Typer, *args: str) -> int:
    """Run `toy` with `args`, as `tp`'s main does, and return its exit code."""
    return run_app(toy, list(args), prog_name="tp")


def test_an_alias_is_absent_from_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(_toy(), "--help") == 0
    shown = capsys.readouterr().out
    assert "hello" in shown
    assert "greet" not in shown


@pytest.mark.parametrize("name", ["world", "nobody"])
def test_an_alias_and_its_new_form_give_the_same_stdout_and_exit_code(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    new_code = _run(_toy(), "hello", "greet", name)
    new = capsys.readouterr()
    old_code = _run(_toy(), "greet", name)
    old = capsys.readouterr()
    assert old.out == new.out == f"hello {name}\n"
    assert old_code == new_code
    assert new.err == ""


def test_an_alias_logs_one_line_naming_the_new_form(capsys: pytest.CaptureFixture[str]) -> None:
    _run(_toy(), "greet", "world")
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert "tp greet is now tp hello greet" in lines[0]


def test_moves_reads_the_map_from_the_registrations() -> None:
    assert moves(get_group(_toy())) == [Move("greet", "hello greet")]


def test_an_alias_without_a_grouped_form_is_refused() -> None:
    toy = _toy()
    alias(toy, "wave")(wave)
    with pytest.raises(ValueError, match="alias wave runs no grouped command"):
        moves(get_group(toy))


def test_every_alias_tp_registers_has_a_grouped_form() -> None:
    # moves raises on an alias whose function no grouped command runs.
    found = moves(get_group(app))
    assert all(" " in move.new for move in found)
