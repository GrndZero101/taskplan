"""CLI parity: every action the TUI can take, and every screen it shows, is a real `tp` command."""

import inspect

import pytest
import typer
from textual.binding import Binding
from typer.core import TyperGroup

from taskplan.actions import (
    AddNote,
    Answer,
    Approve,
    Decide,
    Done,
    FixDependency,
    Focus,
    Open,
    Request,
    SetPriority,
    Unblock,
    Unfocus,
)
from taskplan.cli import app
from taskplan.config import GlobalOptions
from taskplan.launching import Target
from taskplan.queue import Queue
from taskplan.registry import Registry
from taskplan.tui import (
    decisions_screen,
    list_screen,
    mine_screen,
    project_screen,
    projects_screen,
    unlock_screen,
)
from taskplan.tui.app import TpApp
from taskplan.tui.bindings import ACTION_KEYS, SCREEN_COMMANDS
from taskplan.tui.data import Snapshot
from taskplan.tui.keymap import app_bindings
from taskplan.tui.keys import KEYS, Tab
from taskplan.tui.tab_screens import TAB_SCREENS

SAMPLES: list[tuple[Request | Open, str]] = [
    (Approve("p", "C-0001", note="read"), "approve"),
    (Done("p", "T-0001", force_start=True), "done"),
    (Answer("p", "T-0001", 1, "yes"), "answer"),
    (Decide("p", "T-0001", 1, choice="a"), "decide"),
    (Decide("p", "T-0001", 1, recommended=True), "decide"),
    (Decide("p", "T-0001", 1, agent=True), "decide"),
    (Focus("p", ("M-0001",)), "focus"),
    (Unfocus("p", ("M-0001",)), "unfocus"),
    (SetPriority("p", "T-0001", 0), "edit"),
    (Unblock("p", "T-0001"), "unblock"),
    (AddNote("p", "T-0001", "a note"), "note"),
    (FixDependency("p", "T-0002", "T-0001", ("T-0003",)), "edit"),
    (Open("p", "T-0001", Target.browser, link=2), "open"),
]


def parses(argv: list[str]) -> str:
    """Parse `argv` with the real `tp` CLI, running nothing; return the command it resolves to."""
    group = typer.main.get_command(app)
    assert isinstance(group, TyperGroup)
    parent = typer.Context(group, info_name="tp", obj=GlobalOptions())
    name, *rest = argv
    command = group.get_command(parent, name)
    assert command is not None, f"tp has no command {name!r}"
    if isinstance(command, TyperGroup):
        parent = typer.Context(command, info_name=name, parent=parent)
        name, *rest = rest
        command = command.get_command(parent, name)
        assert command is not None, f"tp {argv[0]} has no command {name!r}"
    command.make_context(name, rest, parent=parent)
    return name


@pytest.mark.parametrize(
    ("request_", "command"), SAMPLES, ids=[s[1] + str(i) for i, s in enumerate(SAMPLES)]
)
def test_every_request_argv_parses(request_: Request | Open, command: str) -> None:
    assert parses(request_.argv()) == command


def test_every_bound_key_has_a_cli_command() -> None:
    sampled = {type(sample) for sample, _ in SAMPLES}
    for key, types in ACTION_KEYS.items():
        for request_type in types:
            assert request_type in sampled, (
                f"key {key!r}: no CLI sample for {request_type.__name__}"
            )


def test_every_act_key_is_bound() -> None:
    bound = {binding.key for binding in app_bindings(KEYS) if isinstance(binding, Binding)}
    for key in ACTION_KEYS:
        assert key in bound, f"key {key!r} is in ACTION_KEYS but not bound"


SCREEN_MODULES = (projects_screen, mine_screen, project_screen, unlock_screen, decisions_screen)


def _screen_classes() -> list[str]:
    """Return the name of every `ListScreen` subclass defined in a module of `SCREEN_MODULES`."""
    names: list[str] = []
    for module in SCREEN_MODULES:
        for name, value in inspect.getmembers(module, inspect.isclass):
            defined_here = value.__module__ == module.__name__
            if defined_here and issubclass(value, list_screen.ListScreen):
                names.append(name)
    return [name for name in names if name != "ListScreen"]


def test_every_screen_has_a_cli_command() -> None:
    found = _screen_classes()
    assert "UnlockScreen" in found
    assert "ProjectScreen" in found
    for name in found:
        assert name in SCREEN_COMMANDS, f"screen {name}: no CLI command in SCREEN_COMMANDS"
        argv = SCREEN_COMMANDS[name]
        assert parses(argv) == argv[0]


def test_every_mode_has_a_command() -> None:
    tp_app = TpApp(Snapshot({}, [], Queue([], [])), Registry(version=1))
    assert set(TAB_SCREENS) == set(Tab)
    for tab, build in TAB_SCREENS.items():
        name = type(build(tp_app)).__name__
        assert name in SCREEN_COMMANDS, f"tab {tab}: screen {name} has no CLI command"
        argv = SCREEN_COMMANDS[name]
        assert parses(argv) == argv[0]
