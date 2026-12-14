"""The deny rules catch a guarded command however an agent writes it, and nothing else.

`_matches` follows Claude Code's documented matching for a Bash rule
(https://code.claude.com/docs/en/permissions, checked 2026-12-13): the rule is matched against the
whole command as written; a `*` stands for any text, spaces included; and a trailing ` *` that is
the rule's only wildcard also matches the bare command.
"""

import re

import pytest

from taskplan.claude_setup import DENIED

GUARDED = [
    "tp approve C-0001",
    "tp approve",
    "tp --json approve C-0001",
    "tp --json approve",
    "tp -q approve C-0001",
    "tp --root /work/api approve C-0001",
    "tp task approve C-0001",
    "tp --json task approve C-0001",
    "tp reopen T-0001 --reason again",
    "tp --json reopen T-0001",
    "tp task reopen T-0001",
    "tp edit T-0001 --allow-path src/x.py",
    "tp edit T-0001 --allow-path=src/x.py",
    "tp --json edit T-0001 --allow-path src/x.py",
    "tp task edit T-0001 --allow-path=src/x.py",
    "tp add Fix --allow-path src/x.py",
    "tp --json task add Fix --allow-path=src/x.py",
    "tp unblock T-0001 --reset-rounds",
    "tp --json unblock T-0001 --reset-rounds",
    "tp task unblock T-0001 --reset-rounds",
]
ALLOWED = [
    'tp note T-0001 "waiting for the owner to approve it"',
    'tp task note T-0001 "reopen it if the review fails"',
    "tp next --start --brief",
    "tp --json task next --start --brief",
    "tp edit T-0001 --rm-allow-path src/x.py",
    "tp show C-0001",
    "tp task show C-0001",
    "tp unblock T-0001",
    "tp --json task unblock T-0001",
    'tp add "Approve the budget" --verify true',
    'tp question ask T-0001 "May I approve it?"',
]


def _matches(rule: str, command: str) -> bool:
    """Return True when the Bash rule `rule` matches `command`, as Claude Code documents it."""
    pattern = rule.removeprefix("Bash(").removesuffix(")")
    regex = re.escape(pattern).replace(r"\*", ".*")
    if pattern.endswith(" *") and pattern.count("*") == 1:
        regex = regex.removesuffix(r"\ .*") + r"(?:\ .*)?"
    return re.fullmatch(regex, command, re.DOTALL) is not None


def _denied(command: str) -> bool:
    """Return True when some rule in `DENIED` matches `command`."""
    return any(_matches(rule, command) for rule in DENIED)


@pytest.mark.parametrize("command", GUARDED)
def test_a_guarded_command_is_denied_however_it_is_written(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize("command", ALLOWED)
def test_a_command_that_only_mentions_a_guarded_verb_is_allowed(command: str) -> None:
    assert not _denied(command)


def test_the_matcher_follows_the_documented_examples() -> None:
    assert _matches("Bash(ls *)", "ls")
    assert _matches("Bash(ls *)", "ls -la")
    assert not _matches("Bash(ls *)", "lsof")
    assert _matches("Bash(git * main)", "git -c core.fsmonitor=x diff main")
    assert not _matches("Bash(git log * main)", "git log main")
