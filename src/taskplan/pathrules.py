"""Path rules: what a task's changed files mean, set in `.plan/config.toml`.

    [[path_rules]]
    glob = "tests/golden/**"
    action = "protect"

    [[path_rules]]
    glob = "src/app/core/**"
    action = "tag"
    tag = "calc"

A `protect` rule refuses `tp task done` of a task that changed a matching file, unless the task's own
`allow_paths` lets it. A `tag` rule adds its tag to a task that changed a matching file. Globs are
relative to the repository root with `/` separators, `**` crosses directories, and matching is
`pathlib`'s: case-insensitive on Windows, case-sensitive elsewhere (`matches`).

`evaluate` applies the rules to a list of changed files (`changes.py` computes them) and returns a
`PathReport`: each file with the rules it matches, the protected files the task does not allow, and
the tags implied. `rule_problems` is what `tp store check` reports about the rules themselves.
"""

import dataclasses
from collections.abc import Iterable, Sequence
from pathlib import PurePath

from pydantic import BaseModel, ConfigDict

from .graph import Problem
from .models import normalize_glob

PROTECT = "protect"
TAG = "tag"
ACTIONS = (PROTECT, TAG)


class PathRule(BaseModel):
    """One `[[path_rules]]` entry. `action` is checked by `tp store check`, not on load."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    glob: str
    action: str
    tag: str | None = None


def matches(path: str, glob: str) -> bool:
    """Return True when the repo-relative `path` matches `glob`, as `pathlib` matches on this OS.

    Args:
        path: The repo-relative path.
        glob: The glob to match it against.

    Returns:
        True when the path matches.
    """
    return PurePath(path).full_match(normalize_glob(glob))


def rule_problems(rules: Sequence[PathRule]) -> list[Problem]:
    """Return a problem for each rule with an unknown action, or a tag rule naming no tag.

    Args:
        rules: The `path_rules` setting.

    Returns:
        The problems found, in rule order.
    """
    problems: list[Problem] = []
    for number, rule in enumerate(rules, start=1):
        target = f"path_rules[{number}]"
        if rule.action not in ACTIONS:
            message = (
                f"path rule {number} ({rule.glob}) has action {rule.action!r}; "
                f"use one of {', '.join(ACTIONS)}"
            )
            problems.append(Problem("path-rule-action", target, message))
        elif rule.action == TAG and not (rule.tag or "").strip():
            message = f'path rule {number} ({rule.glob}) is a tag rule with no tag; add tag = "..."'
            problems.append(Problem("path-rule-tag", target, message))
    return problems


@dataclasses.dataclass(frozen=True)
class FileMatch:
    """One changed file and the rules it matches."""

    path: str
    rules: list[PathRule]
    protected: bool
    allowed: bool


@dataclasses.dataclass(frozen=True)
class PathReport:
    """What the rules make of a task's changed files."""

    files: list[FileMatch]
    blocked: list[FileMatch]
    implied_tags: list[str]


def _allowed(path: str, allow: Iterable[str]) -> bool:
    """Return True when one of the task's `allow_paths` globs matches `path`."""
    return any(matches(path, glob) for glob in allow)


def _match_file(path: str, rules: Sequence[PathRule], allow: Sequence[str]) -> FileMatch:
    """Return the rules `path` matches, and whether it is protected and allowed."""
    matched = [rule for rule in rules if matches(path, rule.glob)]
    protected = any(rule.action == PROTECT for rule in matched)
    return FileMatch(
        path=path, rules=matched, protected=protected, allowed=protected and _allowed(path, allow)
    )


def evaluate(files: Sequence[str], rules: Sequence[PathRule], allow: Sequence[str]) -> PathReport:
    """Apply `rules` to the changed `files` of a task whose allowances are `allow`.

    Args:
        files: The task's changed files, repo-relative.
        rules: The `path_rules` setting.
        allow: The task's `allow_paths` globs.

    Returns:
        Each file's matches, those blocked, and the tags the rules imply.
    """
    report: list[FileMatch] = []
    tags: list[str] = []
    for path in files:
        found = _match_file(path, rules, allow)
        report.append(found)
        for rule in found.rules:
            if rule.action == TAG and rule.tag and rule.tag not in tags:
                tags.append(rule.tag)
    blocked = [found for found in report if found.protected and not found.allowed]
    return PathReport(files=report, blocked=blocked, implied_tags=tags)
