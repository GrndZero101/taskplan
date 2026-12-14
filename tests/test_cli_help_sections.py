"""T-0134: `tp --help` and `tp task --help` list their commands under headings, in plain text."""

import re

import typer
from typer.core import TyperGroup
from typer.main import get_command
from typer.testing import CliRunner

from taskplan.cli import app, task_app
from taskplan.help_sections import UNSECTIONED, RootGroup, SectionedGroup, unsectioned
from tests.helpers import Runner

_BOX_DRAWING = re.compile("[─-╿]")
_HEADING = re.compile(r"^(\w+):$")
_ENTRY = re.compile(r"^  (\S+)")


def _sections(text: str) -> dict[str, list[str]]:
    """Return each heading of a help text after Options, with the command names under it."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading is not None:
            name = heading.group(1)
            current = None if name == "Options" else sections.setdefault(name, [])
            continue
        entry = _ENTRY.match(line)
        if entry is not None and current is not None:
            current.append(entry.group(1))
    return sections


def _group(typer_app: typer.Typer) -> SectionedGroup:
    command = get_command(typer_app)
    assert isinstance(command, SectionedGroup)
    return command


def _context(group: TyperGroup):
    return group.make_context("tp", [], resilient_parsing=True)


def _visible(group: TyperGroup) -> list[str]:
    context = _context(group)
    names: list[str] = []
    for name in group.list_commands(context):
        command = group.get_command(context, name)
        if command is not None and not command.hidden:
            names.append(name)
    return names


def test_root_help_lists_the_four_sections_in_order(tp: Runner) -> None:
    result = tp("--help")
    assert result.code == 0, result.err
    assert list(_sections(result.out)) == ["Work", "Views", "Plan", "Setup"]


def test_task_help_lists_loop_manage_and_owner(tp: Runner) -> None:
    result = tp("task", "--help")
    assert result.code == 0, result.err
    sections = _sections(result.out)
    assert list(sections) == ["Loop", "Manage", "Owner"]
    assert sections["Loop"][:2] == ["next", "start"]
    assert sections["Owner"][-1] == "approve"


def test_every_visible_command_sits_under_exactly_one_heading(tp: Runner) -> None:
    for argv, typer_app in ((["--help"], app), (["task", "--help"], task_app)):
        listed: list[str] = []
        for names in _sections(tp(*argv).out).values():
            listed.extend(names)
        visible = _visible(_group(typer_app))
        assert sorted(listed) == sorted(visible), argv
        assert len(listed) == len(set(listed)), argv


def test_root_help_holds_thirteen_entries_and_no_alias(tp: Runner) -> None:
    listed: list[str] = []
    for names in _sections(tp("--help").out).values():
        listed.extend(names)
    assert len(listed) == 13
    for alias in ("next", "done", "approve", "ask", "focus", "check", "merge-file"):
        assert alias not in listed


def test_help_is_plain_text(tp: Runner) -> None:
    for argv in (["--help"], ["task", "--help"]):
        out = tp(*argv).out
        assert "\x1b" not in out, argv
        assert _BOX_DRAWING.search(out) is None, argv


def test_no_command_lacks_a_section() -> None:
    for typer_app in (app, task_app):
        group = _group(typer_app)
        assert unsectioned(group, _context(group)) == []


def _stray() -> None:
    """A command no section names."""


def _known() -> None:
    """A command the Work section names."""


def test_a_command_without_a_section_shows_under_other_and_is_reported() -> None:
    stray_app = typer.Typer(rich_markup_mode=None, cls=RootGroup)
    stray_app.command("task")(_known)
    stray_app.command("stray")(_stray)
    group = _group(stray_app)
    assert unsectioned(group, _context(group)) == ["stray"]
    result = CliRunner().invoke(stray_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert _sections(result.output) == {"Work": ["task"], UNSECTIONED: ["stray"]}
