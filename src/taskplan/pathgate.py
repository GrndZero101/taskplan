"""The path-rule step of `tp task done`: refuse protected changes, and find the tags changes imply.

It runs after the status checks and before the verify command. With no rules configured it does
nothing and makes no git call. Otherwise:

1. a rule `tp store check` would report (`pathrules.rule_problems`) refuses the close: a guard that is
   wrong must not silently pass;
2. outside a git repository the rules are skipped, and the outcome says so;
3. the task's changed files (`changes.task_changes`) are matched against the rules
   (`pathrules.evaluate`); a protected file the task's `allow_paths` does not cover refuses the
   close with `E_PROTECTED_PATH`;
4. the tags of the `tag` rules matched, less those the task already has, are returned, for the
   gate to add when it records the close.

Only tasks, bugs and chores are checked: a milestone or a checkpoint is not where files change.
"""

import dataclasses
from collections.abc import Sequence
from pathlib import Path

from .changes import task_changes
from .errors import ErrorCode, TpError
from .gitinfo import Runner
from .models import Kind, Task
from .pathrules import PROTECT, PathReport, PathRule, evaluate, rule_problems

SKIPPED_NO_REPO = "skipped: not a git repository"


@dataclasses.dataclass(frozen=True)
class PathOutcome:
    """What the path rules found: tags to add, or why they were skipped."""

    implied_tags: list[str]
    skipped: str | None = None


def _invalid_rules(rules: Sequence[PathRule]) -> TpError | None:
    """Return the error for rules `tp store check` would report, or None when they are sound."""
    problems = rule_problems(rules)
    if not problems:
        return None
    return TpError(
        ErrorCode.E_VALIDATION,
        "the path rules in .plan/config.toml are invalid: "
        + "; ".join(problem.message for problem in problems),
        details={"problems": [vars(problem) for problem in problems]},
        hint="fix the [[path_rules]] entries; `tp store check` lists them",
    )


def _protected(task: Task, report: PathReport) -> TpError:
    """Return the `E_PROTECTED_PATH` error naming each protected file and its globs."""
    files: list[dict[str, object]] = []
    for found in report.blocked:
        globs = [rule.glob for rule in found.rules if rule.action == PROTECT]
        files.append({"path": found.path, "globs": globs})
    names = ", ".join(found.path for found in report.blocked)
    return TpError(
        ErrorCode.E_PROTECTED_PATH,
        f"{task.id} changed protected files: {names}",
        details={"id": task.id, "files": files},
        hint=(
            "undo the change to those files, or have a person allow it at a terminal: "
            f'tp task edit {task.id} --allow-path "GLOB"'
        ),
    )


def check_paths(
    task: Task, rules: Sequence[PathRule], root: Path, main_ref: str, run: Runner
) -> PathOutcome | None:
    """Apply the path rules to `task`'s changes; None when there are no rules to apply.

    Args:
        task: The task being closed.
        rules: The project's path rules.
        root: The repo root.
        main_ref: The ref the task's changes are measured against.
        run: Runs git; replaced in tests.

    Returns:
        The outcome, with the tags the rules imply; `None` for a milestone, a checkpoint or no
        rules.

    Raises:
        TpError: `E_VALIDATION` when the path rules are invalid; `E_PROTECTED_PATH` when the task
            changed a protected file.
    """  # noqa: DOC501, DOC502 - ruff reads `raise _protected(...)` as a class; it raises TpError
    if not rules or task.kind in {Kind.milestone, Kind.checkpoint}:
        return None
    invalid = _invalid_rules(rules)
    if invalid is not None:
        raise invalid
    changes = task_changes(root, main_ref, run)
    if not changes.in_repo:
        return PathOutcome(implied_tags=[], skipped=SKIPPED_NO_REPO)
    report = evaluate(changes.files, rules, task.allow_paths)
    if report.blocked:
        raise _protected(task, report)
    implied = [tag for tag in report.implied_tags if tag not in task.tags]
    return PathOutcome(implied_tags=implied)
