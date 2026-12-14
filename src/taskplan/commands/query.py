"""Read-only commands: next, show, list, status, log, check and trailer."""

import dataclasses
import sys
from datetime import UTC, datetime
from typing import Annotated, Any

import typer
from loguru import logger
from rich.text import Text

from ..blind import blind_markdown, blind_view
from ..commits import CommitIndex, trailer_line
from ..docs import DocStore
from ..errors import ErrorCode, TpError, task_not_found
from ..feature_line import drift_problem
from ..features import data_features_used
from ..graph import Problem, check_tasks
from ..merge_install import missing_driver_problems
from ..models import Kind, Status, Task, id_sort_key
from ..options import Runtime, expand_id, expand_ids, runtime
from ..output import err
from ..parents import parent_warnings, unreconciled
from ..pathrules import rule_problems
from ..person_steps import missing_steps
from ..queries import TaskFilter, filter_tasks, listed_statuses, summarize
from ..refs import ref_problems
from ..render.progress import glyphs_for
from ..render.table import event_table, problem_table, status_view, task_detail, task_table
from ..replacing import cancelled_dependencies
from ..sensitive import missing_checkpoints
from ..store import Store
from ..transitions import children_of, is_ready, open_dependencies
from ..waits import WaitReader, describe_waiting, unsatisfied, wait_problems
from .args import OwnerOption, TaskIdArg, lean_fields, linked_docs, moved, task_data
from .board import (
    AllProjectsOption,
    BoardOrder,
    DescOption,
    GroupsOption,
    SortOption,
    board_groups,
    board_list,
    board_status,
    check_board_flags,
)
from .brief import emit_brief
from .list_rows import listed_data
from .next_up import nothing_ready, pick_next
from .start import claim

ParentOption = Annotated[
    str | None,
    typer.Option("--parent", help="Only tasks under this milestone.", callback=expand_id),
]
StatusOption = Annotated[
    list[Status] | None, typer.Option("--status", help="Only this status; repeatable.")
]
KindOption = Annotated[Kind | None, typer.Option("--kind", help="Only this kind.")]
TagOption = Annotated[str | None, typer.Option("--tag", help="Only tasks with this tag.")]
EveryStatusOption = Annotated[
    bool,
    typer.Option("--all", help="Every status, done and cancelled too; --status still narrows it."),
]
FullRowsOption = Annotated[
    bool,
    typer.Option(
        "--full-rows", help="As JSON, a task object per task (descriptions too), not a row."
    ),
]
ReadyOption = Annotated[bool, typer.Option("--ready", help="Only ready tasks.")]
ParkedOption = Annotated[
    bool, typer.Option("--parked", help="Only parked tasks: off the critical path, set aside.")
]
LimitOption = Annotated[int | None, typer.Option("--limit", min=1, help="At most this many.")]
FailEmptyOption = Annotated[bool, typer.Option("--fail-empty", help="Exit 3 when nothing matches.")]
TaskFilterOption = Annotated[
    str | None, typer.Option("--task", help="Only events for this task or doc.", callback=expand_id)
]
SinceOption = Annotated[
    datetime | None, typer.Option("--since", help="Only events at or after this time (UTC).")
]
CommitsOption = Annotated[
    bool,
    typer.Option(
        "--commits", help="Also report done tasks with no commit on main_ref and no trailer."
    ),
]
StartOption = Annotated[
    bool,
    typer.Option(
        "--start", help="Claim the task as `tp task start ID` would, and print it, now doing."
    ),
]
NextBranchOption = Annotated[
    bool, typer.Option("--branch", help="With --start: first cut its branch, on a clean tree.")
]
BriefOption = Annotated[
    bool,
    typer.Option("--brief", help="With --start: print what `tp task brief ID` prints instead."),
]
TaskIdsArg = Annotated[
    list[str], typer.Argument(help="Task ids.", show_default=False, callback=expand_ids)
]
BlindOption = Annotated[
    bool,
    typer.Option(
        "--blind", help="Only what the task asks for: no notes, files, verify result or commit."
    ),
]


def _tasks_by_id(tasks: list[Task]) -> dict[str, Task]:
    """Return tasks indexed by id."""
    return {task.id: task for task in tasks}


def _show_data(
    task: Task,
    context: dict[str, Task],
    index: CommitIndex | None = None,
    reader: WaitReader | None = None,
) -> dict[str, Any]:
    """Return a task's JSON plus what is derived from the store and, given an index, from git.

    With `reader`, a task waiting on other projects also gets `waits`: the state of each.
    """
    data = task_data(task)
    held = unsatisfied([task], reader) if reader is not None else {}
    data["ready"] = is_ready(task, context, held)
    if reader is not None and task.waits_on:
        data["waits"] = [dataclasses.asdict(reader.state_of(entry)) for entry in task.waits_on]
    data["waiting_on"] = open_dependencies(task, context)
    data["children"] = [child.id for child in children_of(task.id, context)]
    if index is not None:
        data["merged_in"] = index.merged_in(task)
    return data


def _refuse_flags_without_start(*, start: bool, branch: bool, brief: bool) -> None:
    """Refuse `--branch` or `--brief` given without `--start`.

    Raises:
        TpError: `E_USAGE`, naming the flag.
    """
    if start or not (branch or brief):
        return
    flag = "--branch" if branch else "--brief"
    raise TpError(
        ErrorCode.E_USAGE,
        f"{flag} needs --start: it applies to the task tp task next claims",
        details={"flag": flag},
        hint=f"run tp task next --start {flag}, or drop {flag}",
    )


def _start_next(rt: Runtime, task_id: str, *, branch: bool, brief: bool) -> None:
    """Claim `task_id` as `tp task start` does, then print it lean (whole with --full) or its brief."""
    claimed = claim(rt, task_id, branch=branch)
    if brief:
        emit_brief(rt, task_id)
        return
    whole = claimed.whole()
    shown = whole if rt.settings.full else lean_fields(whole)
    rt.emitter.ok(shown, moved(claimed.task), brief=task_id)


def next_command(
    ctx: typer.Context,
    *,
    parent: ParentOption = None,
    start: StartOption = False,
    branch: NextBranchOption = False,
    brief: BriefOption = False,
) -> None:
    """Print the highest-priority ready task (exit 3 if none is ready); --start claims it."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    _refuse_flags_without_start(start=start, branch=branch, brief=brief)
    pick = pick_next(rt.store(), rt.settings.require_parent, parent)
    task = pick.task
    if task is None:
        raise nothing_ready(pick)
    if start:
        _start_next(rt, task.id, branch=branch, brief=brief)
        return
    data = _show_data(task, pick.context, reader=pick.reader)
    shown = data if rt.settings.full else lean_fields(data)
    rt.emitter.ok(shown, task_detail(task, pick.context), brief=task.id)


def show_command(ctx: typer.Context, task_id: TaskIdArg, *, blind: BlindOption = False) -> None:
    """Print one task in full: notes, dependencies and last verify; or blind, only its ask."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    store = rt.store()
    context = _tasks_by_id(store.load_tasks())
    task = context.get(task_id)
    if task is None:
        raise task_not_found(task_id)
    if blind:
        docs = linked_docs(DocStore(store.paths.docs, rt.settings.doc_prefix), store.paths.root)
        view = blind_view(task, docs)
        rt.emitter.text(view, blind_markdown(view))
        return
    index = rt.commit_index()
    merged = index.merged_in(task) if index is not None else None
    data = _show_data(task, context, index, WaitReader())
    shown = data if rt.settings.full else lean_fields(data)
    rt.emitter.ok(shown, task_detail(task, context, merged), brief=task.id)


def list_command(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    status: StatusOption = None,
    every: EveryStatusOption = False,
    kind: KindOption = None,
    parent: ParentOption = None,
    tag: TagOption = None,
    ready: ReadyOption = False,
    parked: ParkedOption = False,
    limit: LimitOption = None,
    fail_empty: FailEmptyOption = False,
    owner: OwnerOption = None,
    full_rows: FullRowsOption = False,
    all_projects: AllProjectsOption = False,
    group: GroupsOption = None,
) -> None:
    """List open tasks (todo, doing, blocked), filtered; --all for every status.

    As JSON, one row per task; --full-rows for task objects. With --all-projects, across every
    registered project.
    """  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    groups = board_groups(group)
    check_board_flags(rt, all_projects=all_projects, groups=groups)
    wanted = TaskFilter(
        statuses=listed_statuses(status, every=every),
        kind=kind,
        parent=parent,
        tag=tag,
        ready=ready,
        limit=limit,
        owner=owner,
        parked=parked,
    )
    if all_projects:
        board_list(rt, wanted, groups, fail_empty=fail_empty, full_rows=full_rows)
        return
    context = _tasks_by_id(rt.store().load_tasks())
    if ready:
        held = frozenset(unsatisfied(context.values(), WaitReader()))
        wanted = dataclasses.replace(wanted, held=held)
    matched = filter_tasks(context, wanted)
    if fail_empty and not matched:
        raise TpError(ErrorCode.E_EMPTY, "no task matches the filters")
    ids = "\n".join(task.id for task in matched)
    full = rt.settings.full
    data = [listed_data(task, full=full, full_rows=full_rows) for task in matched]
    rt.emitter.ok(data, task_table(matched, context), brief=ids)


def status_command(
    ctx: typer.Context,
    *,
    all_projects: AllProjectsOption = False,
    group: GroupsOption = None,
    sort: SortOption = None,
    desc: DescOption = False,
) -> None:
    """Summarize the store: counts by status, doing, ready, next and blocked; or every project."""
    rt = runtime(ctx)
    groups = board_groups(group)
    order = BoardOrder(by=sort, descending=desc)
    check_board_flags(rt, all_projects=all_projects, groups=groups, sorting=order.given)
    if all_projects:
        board_status(rt, groups, order)
        return
    tasks = _tasks_by_id(rt.store().load_tasks())
    waiting = describe_waiting(unsatisfied(tasks.values(), WaitReader()))
    guard = unreconciled(tasks, rt.settings.require_parent)
    summary = summarize(tasks, rt.settings.signoff_rules, waiting, guard)
    icons = glyphs_for(rt.settings.icons, sys.stdout.encoding)
    rt.emitter.ok(summary, status_view(summary, icons), brief=summary.next or "")


def log_command(
    ctx: typer.Context, *, task: TaskFilterOption = None, since: SinceOption = None
) -> None:
    """Show the audit log of every change."""
    rt = runtime(ctx)
    events = rt.store().load_events()
    if task is not None:
        events = [event for event in events if event.target == task]
    if since is not None:
        cutoff = since if since.tzinfo else since.replace(tzinfo=UTC)
        events = [event for event in events if event.ts >= cutoff]
    data = [event.model_dump(mode="json") for event in events]
    rt.emitter.ok(data, event_table(events))


def _commit_problems(rt: Runtime, tasks: dict[str, Task]) -> list[Problem]:
    """Return a problem for each done task, bug or chore with no commit found on `main_ref`.

    Raises:
        TpError: `E_USAGE` when no git repository resolves `main_ref`.
    """
    index = rt.commit_index()
    if index is None:
        main_ref = rt.settings.main_ref
        raise TpError(
            ErrorCode.E_USAGE,
            f"--commits needs a git repository where {main_ref} resolves",
            details={"main_ref": main_ref},
            hint="run it inside the repository, or set main_ref in .plan/config.toml",
        )
    trailer = rt.settings.commit_trailer
    problems: list[Problem] = []
    for task in sorted(tasks.values(), key=_by_id):
        if task.status is not Status.done or task.kind in {Kind.milestone, Kind.checkpoint}:
            continue
        if index.merged_in(task):
            continue
        message = (
            f"{task.id} is done but no commit on {index.main_ref} holds it: no reachable "
            f"commit recorded and no `{trailer_line(trailer, task.id)}` trailer"
        )
        problems.append(Problem("no-commit", task.id, message))
    return problems


def _by_id(task: Task) -> tuple[str, int]:
    """Return the sort key that orders tasks by id."""
    return id_sort_key(task.id)


def _collect_problems(store: Store, doc_prefix: str) -> tuple[int, list[Problem]]:
    """Return the task count and every problem in the store, reporting unreadable files.

    Refs to the repository's files are resolved against the store's root (`refs.py`).
    """
    try:
        context = _tasks_by_id(store.load_tasks())
    except TpError as exc:
        return 0, [Problem("schema", str(store.paths.tasks), exc.message)]
    try:
        doc_ids = {doc.doc.id for doc in DocStore(store.paths.docs, doc_prefix).all()}
    except TpError as exc:
        return len(context), [Problem("schema", str(store.paths.docs), exc.message)]
    problems = check_tasks(context, doc_ids)
    problems.extend(ref_problems(context, store.paths.root))
    try:
        drift = drift_problem(store.paths.config, data_features_used(context.values()))
    except TpError as exc:
        drift = Problem("schema", str(store.paths.config), exc.message)
    if drift is not None:
        problems.append(drift)
    return len(context), problems


def _wait_problems(rt: Runtime, store: Store) -> tuple[list[Problem], list[Problem]]:
    """Return the errors and warnings in the store's waits on other projects; logs the warnings."""
    waiting = [task for task in store.load_tasks() if task.waits_on]
    if not waiting:
        return [], []
    errors, warnings = wait_problems(waiting, rt.wait_context(), WaitReader())
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return errors, warnings


def _cancelled_warnings(store: Store, count: int) -> list[Problem]:
    """Return the `cancelled-dependency` warnings for the store's open tasks, logging each."""
    if not count:
        return []
    warnings = cancelled_dependencies(_tasks_by_id(store.load_tasks()))
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return warnings


def _steps_warnings(store: Store, count: int) -> list[Problem]:
    """Return the `no-steps` warnings for the store's checkpoints, logging each."""
    if not count:
        return []
    warnings = missing_steps(store.load_tasks())
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return warnings


def _parent_warnings(rt: Runtime, store: Store, count: int) -> list[Problem]:
    """Return the `orphan` and `duplicate-inbox` warnings for the store, logging each."""
    if not count:
        return []
    warnings = parent_warnings(_tasks_by_id(store.load_tasks()), rt.settings.require_parent)
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return warnings


def _merge_driver_warnings(store: Store) -> list[Problem]:
    """Return the `merge-driver-missing` warnings for the store's clone, logging each."""
    warnings = missing_driver_problems(store.paths.root)
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return warnings


def check_command(ctx: typer.Context, *, commits: CommitsOption = False) -> None:
    """Validate the store: schema, dangling references, cycles (exit 1 on problems)."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    store = rt.store()
    count, problems = _collect_problems(store, rt.settings.doc_prefix)
    problems.extend(rule_problems(rt.settings.path_rules))
    wait_errors, wait_warnings = _wait_problems(rt, store) if count else ([], [])
    problems.extend(wait_errors)
    warnings = [
        *wait_warnings,
        *_steps_warnings(store, count),
        *_cancelled_warnings(store, count),
        *_parent_warnings(rt, store, count),
        *_merge_driver_warnings(store),
    ]
    if count and rt.settings.checkpoint_after_tags:
        tasks = _tasks_by_id(store.load_tasks())
        problems.extend(missing_checkpoints(tasks, rt.settings.checkpoint_after_tags))
    if commits and count:
        problems.extend(_commit_problems(rt, _tasks_by_id(store.load_tasks())))
    if problems:
        if not rt.settings.json_mode:
            err.print(problem_table(problems))
        raise TpError(
            ErrorCode.E_CHECK_FAILED,
            f"{len(problems)} problem(s) in the store",
            details={"problems": [vars(problem) for problem in problems]},
            hint="fix each problem listed; `tp task edit` changes dependencies",
        )
    data: dict[str, Any] = {"problems": [], "tasks": count}
    if warnings:
        data["warnings"] = [vars(warning) for warning in warnings]
    rt.emitter.ok(data, Text(f"ok: {count} tasks, no problems"))


def trailer_command(ctx: typer.Context, task_ids: TaskIdsArg) -> None:
    """Print commit-message trailers naming tasks, e.g. `Task: T-0012`, one per line."""  # noqa: DOC501 - a command's docstring is its --help
    rt = runtime(ctx)
    context = _tasks_by_id(rt.store().load_tasks())
    for task_id in task_ids:
        if task_id not in context:
            raise task_not_found(task_id)
    lines = [trailer_line(rt.settings.commit_trailer, task_id) for task_id in task_ids]
    text = "\n".join(lines)
    rt.emitter.ok({"trailers": lines, "text": text}, Text(text), brief=text)
