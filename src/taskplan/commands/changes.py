"""`tp task changes ID`: the files a task's branch changed, and the path rules each one matches.

Read-only. The changed files are what `tp task done` checks (`changes.task_changes`): those that differ
between where the branch left `main_ref` and the working tree, plus untracked files, minus
`.plan/`. Each is listed with the rules it matches, whether it is protected and whether the task's
`allow_paths` lets it change. On `main_ref` itself, or outside a repository, the list is empty and
`note` says why.
"""

import dataclasses

import typer
from rich.console import Group, RenderableType
from rich.text import Text

from ..changes import task_changes
from ..errors import task_not_found
from ..options import runtime
from ..pathrules import FileMatch, PathReport, evaluate
from .args import TaskIdArg


@dataclasses.dataclass(frozen=True)
class ChangesView:
    """The JSON shape of `tp task changes`."""

    id: str
    files: list[FileMatch]
    blocked: list[str]
    implied_tags: list[str]
    base: str | None
    note: str | None


def _file_line(found: FileMatch) -> Text:
    """Return one changed file and what its rules say about it."""
    line = Text(found.path)
    for rule in found.rules:
        label = f"tag {rule.tag}" if rule.action == "tag" else rule.action
        line.append(f"  [{label}: {rule.glob}]", style="dim")
    if found.protected:
        verdict = " allowed" if found.allowed else " PROTECTED"
        line.append(verdict, style="green" if found.allowed else "bold red")
    return line


def _human(view: ChangesView) -> RenderableType:
    """Return the changed files for a person."""
    if view.note:
        return Text(f"{view.id}: no changes listed ({view.note})")
    lines: list[RenderableType] = [Text(f"{view.id}: {len(view.files)} changed file(s)")]
    lines.extend(_file_line(found) for found in view.files)
    if view.implied_tags:
        lines.append(Text(f"implies tags: {', '.join(view.implied_tags)}"))
    return Group(*lines)


def changes_command(ctx: typer.Context, task_id: TaskIdArg) -> None:
    """List the files the task's branch changed, and the path rules each matches; changes nothing."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    store = rt.store()
    tasks = {task.id: task for task in store.load_tasks()}
    task = tasks.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    changes = task_changes(store.paths.root, rt.settings.main_ref)
    report: PathReport = evaluate(changes.files, rt.settings.path_rules, task.allow_paths)
    view = ChangesView(
        id=task.id,
        files=report.files,
        blocked=[found.path for found in report.blocked],
        implied_tags=[tag for tag in report.implied_tags if tag not in task.tags],
        base=changes.base,
        note=changes.note,
    )
    brief = "\n".join(found.path for found in report.files)
    rt.emitter.ok(view, _human(view), brief=brief)
