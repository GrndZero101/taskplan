"""All markdown export: the board, one task, one doc, and the combined plan.

Output is deterministic: ids are sorted, dates come from the store, and the only clock reading is
the optional header timestamp (`ExportOptions.exported_at`), so re-exporting an unchanged store
gives an identical file.

How the pieces fit: `task_line` renders one checklist item (plus `_note_lines` / `_meta_lines`
beneath it). `board_groups` groups those lines by milestone, and `blocker_lines` lists blocked
tasks. `board_markdown` is a header plus both; `plan_markdown` is approved docs (`_doc_section`)
plus the groups demoted a level plus the blockers. `task_markdown` and `doc_markdown` render one
record in full.
"""

import dataclasses
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from enum import StrEnum

from ..docs import DocFile
from ..models import CLOSED, Kind, Status, Task, id_sort_key
from ..parked import is_parked, is_parked_milestone
from ..transitions import children_of, open_dependencies
from .mdtext import (
    code_span,
    day,
    demote_headings,
    fenced,
    join_blocks,
    minute,
    one_line,
    strip_leading_title,
    table,
)

LAST_NOTES = 3
SHA_SHORT = 7


class NotesMode(StrEnum):
    """How many notes each task shows."""

    all = "all"
    last = "last"
    none = "none"


@dataclasses.dataclass(frozen=True)
class ExportOptions:
    """Options shared by every export target."""

    project: str = "project"
    statuses: Collection[Status] = ()
    notes: NotesMode = NotesMode.last
    include_meta: bool = False
    exported_at: datetime | None = None
    # Main-line commits holding each task's work, looked up in git by the caller (`commits.py`).
    merged_in: Mapping[str, Sequence[str]] = dataclasses.field(default_factory=dict)
    # Each task's unsatisfied waits on other projects, described, by the caller (`waits.py`).
    waiting: Mapping[str, Sequence[str]] = dataclasses.field(default_factory=dict)

    def shows(self, task: Task) -> bool:
        """Return True when the status filter lets `task` through.

        Args:
            task: The task to test.

        Returns:
            True when no status filter is set or the task's status is in it.
        """
        return not self.statuses or task.status in self.statuses


def _by_id(task: Task) -> tuple[str, int]:
    """Return the key that sorts tasks by id."""
    return id_sort_key(task.id)


def _checkpoint_suffix(task: Task, tasks: Mapping[str, Task]) -> str | None:
    """Return a checkpoint's suffix: approved by whom and when, or awaiting approval."""
    if task.kind is not Kind.checkpoint:
        return None
    if task.status is Status.done and task.approval is not None:
        who = task.approval.git_user or task.approval.actor
        return f" — approved by {one_line(who)} {day(task.approval.ts)}"
    if task.status is Status.todo and not open_dependencies(task, tasks):
        return " — awaiting approval"
    return None


def _suffix(task: Task, tasks: Mapping[str, Task]) -> str:
    """Return what follows a task's title on its checklist line."""
    checkpoint = _checkpoint_suffix(task, tasks)
    if checkpoint is not None:
        return checkpoint
    if task.status is Status.done:
        sha = f", {task.commit[:SHA_SHORT]}" if task.commit else ""
        return f" — done {day(task.done_at)}{sha}"
    if task.status is Status.cancelled:
        return " — cancelled"
    if task.status is Status.doing:
        verify = f" · verify: {code_span(task.verify)}" if task.verify else ""
        return f" — **doing**{verify}"
    return _open_suffix(task, tasks)


def _open_suffix(task: Task, tasks: Mapping[str, Task]) -> str:
    """Return what follows a todo or blocked task's title: blocked, parked, or what it waits on."""
    if task.status is Status.blocked:
        return f" — blocked: {one_line(task.blocked_reason or '')}"
    if task.parked is not None:
        reason = task.parked.reason
        return f" — parked: {one_line(reason)}" if reason else " — parked"
    waiting = open_dependencies(task, tasks)
    return f" — waiting on {', '.join(waiting)}" if waiting else ""


def task_line(task: Task, tasks: Mapping[str, Task]) -> str:
    """Return one task as a checklist item, e.g. `- [ ] T-0003 OAuth callback — **doing**`.

    Args:
        task: The task to render.
        tasks: Every task in the store, to look its dependencies up in.

    Returns:
        The checklist line.
    """
    title = one_line(task.title)
    if task.status is Status.cancelled:
        return f"- [x] ~~{task.id} {title}~~{_suffix(task, tasks)}"
    mark = "x" if task.status is Status.done else " "
    return f"- [{mark}] {task.id} {title}{_suffix(task, tasks)}"


def _selected_notes(task: Task, mode: NotesMode) -> list[str]:
    """Return the notes to show, oldest first, as `date — text`."""
    if mode is NotesMode.none:
        return []
    notes = task.notes if mode is NotesMode.all else task.notes[-LAST_NOTES:]
    return [f"{minute(note.ts)} — {one_line(note.text)}" for note in notes]


def _note_lines(task: Task, options: ExportOptions) -> list[str]:
    """Return a task's notes as nested list items."""
    return [f"  - {note}" for note in _selected_notes(task, options.notes)]


def _meta_lines(task: Task, options: ExportOptions) -> list[str]:
    """Return a task's meta as a nested list item, when asked for."""
    if not options.include_meta or not task.meta:
        return []
    pairs = ", ".join(f"{key}={task.meta[key]}" for key in sorted(task.meta))
    return [f"  - meta: {one_line(pairs)}"]


def _item_lines(task: Task, tasks: Mapping[str, Task], options: ExportOptions) -> list[str]:
    """Return a task's checklist line with its notes and meta beneath it."""
    return [task_line(task, tasks), *_note_lines(task, options), *_meta_lines(task, options)]


def _milestone_heading(milestone: Task, tasks: Mapping[str, Task], level: int) -> str:
    """Return a milestone heading with its progress, e.g. `## M-0001 Auth (3/5)`."""
    if is_parked_milestone(milestone):
        count = sum(1 for child in children_of(milestone.id, tasks) if is_parked(child))
        return f"{'#' * level} {milestone.id} {one_line(milestone.title)} ({count} parked)"
    children = [
        child for child in children_of(milestone.id, tasks) if child.status is not Status.cancelled
    ]
    done = sum(1 for child in children if child.status is Status.done)
    state = f" — {milestone.status}" if milestone.status is not Status.todo else ""
    return (
        f"{'#' * level} {milestone.id} {one_line(milestone.title)} ({done}/{len(children)}){state}"
    )


def _milestone_group(
    milestone: Task, tasks: Mapping[str, Task], options: ExportOptions, level: int
) -> list[str]:
    """Return a milestone's heading and its shown children, or nothing if none is shown."""
    children = sorted(children_of(milestone.id, tasks), key=_by_id)
    lines: list[str] = []
    for child in children:
        if options.shows(child):
            lines.extend(_item_lines(child, tasks, options))
    if not lines and not options.shows(milestone):
        return []
    heading = _milestone_heading(milestone, tasks, level)
    detail = [*_note_lines(milestone, options), *_meta_lines(milestone, options)]
    body = [line.removeprefix("  ") for line in detail] + lines
    return [heading, "", *body] if body else [heading]


def board_groups(
    tasks: Mapping[str, Task], options: ExportOptions, level: int = 2
) -> list[list[str]]:
    """Return one block per milestone, then one for tasks with no milestone, then the Parked one.

    Args:
        tasks: Every task in the store, by id.
        options: The export options; its status filter picks the tasks shown.
        level: The heading level of each block's title.

    Returns:
        The non-empty blocks, each a list of lines.
    """
    ordered = sorted(tasks.values(), key=_by_id)
    milestones = [task for task in ordered if task.kind is Kind.milestone]
    working = [task for task in milestones if not is_parked_milestone(task)]
    blocks = [_milestone_group(task, tasks, options, level) for task in working]
    loose: list[str] = []
    for task in ordered:
        if task.kind is not Kind.milestone and task.parent is None and options.shows(task):
            loose.extend(_item_lines(task, tasks, options))
    if loose:
        blocks.append([f"{'#' * level} Other tasks", "", *loose])
    aside = [task for task in milestones if is_parked_milestone(task)]
    blocks.extend(_milestone_group(task, tasks, options, level) for task in aside)
    return [block for block in blocks if block]


def blocker_lines(
    tasks: Mapping[str, Task], options: ExportOptions, title: str = "## Blockers"
) -> list[str]:
    """Return the blocked tasks and their reasons, or nothing when none is blocked or shown.

    Args:
        tasks: Every task in the store, by id.
        options: The export options; its status filter picks the tasks shown.
        title: The heading line of the block.

    Returns:
        The heading and one line per blocked task, or an empty list.
    """
    blocked = [
        task
        for task in sorted(tasks.values(), key=_by_id)
        if task.status is Status.blocked and options.shows(task)
    ]
    if not blocked:
        return []
    return [title, "", *(f"- {task.id}: {one_line(task.blocked_reason or '')}" for task in blocked)]


def _summary_line(tasks: Mapping[str, Task], options: ExportOptions) -> str:
    """Return the quoted line under a title: export time, task count and status counts."""
    counts = dict.fromkeys(Status, 0)
    for task in tasks.values():
        counts[task.status] += 1
    parts = [f"{len(tasks)} tasks", f"{counts[Status.done]} done", f"{counts[Status.doing]} doing"]
    parts.append(f"{counts[Status.blocked]} blocked")
    if options.exported_at is not None:
        parts.insert(0, f"Exported {minute(options.exported_at)}")
    return f"> {' · '.join(parts)}"


def waiting_lines(tasks: Mapping[str, Task], options: ExportOptions) -> list[str]:
    """Return the tasks waiting on other projects and on what, or nothing when none is.

    Args:
        tasks: Every task in the store, by id.
        options: The export options; `waiting` holds what each task waits on.

    Returns:
        The heading and one line per waiting task, or an empty list.
    """
    lines: list[str] = []
    for task_id in sorted(options.waiting, key=id_sort_key):
        task = tasks.get(task_id)
        if task is None or not options.shows(task):
            continue
        lines.append(f"- {task_id}: {', '.join(options.waiting[task_id])}")
    if not lines:
        return []
    return ["## Waiting on other projects", "", *lines]


def board_markdown(tasks: Mapping[str, Task], options: ExportOptions) -> str:
    """Return the todo board: summary, tasks by milestone, blockers, then waits on other projects.

    Args:
        tasks: Every task in the store, by id.
        options: The export options.

    Returns:
        The board as Markdown.
    """
    header = [f"# Plan board — {options.project}", "", _summary_line(tasks, options)]
    groups = board_groups(tasks, options)
    blocks = [header, *groups, blocker_lines(tasks, options), waiting_lines(tasks, options)]
    return join_blocks(blocks)


def _field_rows(
    task: Task, tasks: Mapping[str, Task], doc_titles: Mapping[str, str], options: ExportOptions
) -> list[tuple[str, str]]:
    """Return the populated fields of a task as table rows."""
    parent = tasks.get(task.parent) if task.parent else None
    deps = [
        f"{dep} ({tasks[dep].status})" if dep in tasks else f"{dep} (missing)"
        for dep in task.depends_on
    ]
    rows = [
        ("Kind", str(task.kind)),
        ("Status", str(task.status)),
        ("Priority", str(task.priority)),
    ]
    optional = [
        ("Parent", f"{parent.id} {parent.title}" if parent else task.parent or ""),
        ("Depends on", ", ".join(deps)),
        ("Waits on", ", ".join(options.waiting.get(task.id, task.waits_on))),
        ("Replaced by", ", ".join(task.replaced_by)),
        ("Owner", "human" if task.owner is not None else ""),
        ("Blocked", task.blocked_reason or ""),
        ("Tags", ", ".join(task.tags)),
        ("Files", ", ".join(task.files)),
        (
            "Docs",
            ", ".join(f"{doc_id} {doc_titles.get(doc_id, '')}".strip() for doc_id in task.docs),
        ),
        ("Created", minute(task.created_at)),
        ("Started", minute(task.started_at)),
        ("Done", minute(task.done_at)),
        ("Commit", task.commit or ""),
        ("Branch", task.branch or ""),
        ("Merged in", ", ".join(sha[:SHA_SHORT] for sha in options.merged_in.get(task.id, ()))),
        ("Approved", _approval_cell(task)),
        ("Rounds", str(task.rounds) if task.rounds else ""),
        ("Sign-offs", "; ".join(f"{a.role} {a.result} by {a.actor}" for a in task.attestations)),
    ]
    rows.extend((label, value) for label, value in optional if value)
    return rows


def _approval_cell(task: Task) -> str:
    """Return who approved a checkpoint and when, with their note; empty when not approved."""
    if task.approval is None:
        return ""
    who = task.approval.git_user or task.approval.actor
    note = f" — {task.approval.note}" if task.approval.note else ""
    return f"by {who}, {minute(task.approval.ts)}{note}"


def _verify_block(task: Task) -> list[str]:
    """Return the verify command and the last verify result."""
    lines: list[str] = []
    if task.verify:
        lines.extend(["## Verify", "", *fenced(task.verify, "bash")])
    result = task.last_verify
    if result is None:
        return lines
    verdict = "passed" if result.passed else "failed"
    timing = f"exit {result.exit_code} · {result.duration_s:g}s · {minute(result.ts)}"
    if lines:
        lines.append("")
    lines.extend(["## Last verify", "", f"**{verdict}** · {timing}"])
    if result.output_tail.strip():
        lines.extend(["", *fenced(result.output_tail, "text")])
    elif result.output_file:
        lines.extend(["", f"Output: {code_span(result.output_file)}, kept out of git."])
    elif result.output_dropped:
        lines.extend(["", 'Output: not kept (`verify_output = "none"`).'])
    return lines


def _question_lines(task: Task) -> list[str]:
    """Return each question as a numbered item, with its answer or `open`."""
    lines: list[str] = []
    for question in task.questions:
        answer = f" — **{one_line(question.answer)}**" if question.answer is not None else " — open"
        lines.append(f"{question.n}. {one_line(question.text)} ({question.actor}){answer}")
    return lines


def task_markdown(
    task: Task,
    tasks: Mapping[str, Task],
    options: ExportOptions,
    doc_titles: Mapping[str, str] | None = None,
) -> str:
    """Return one task in full: fields, description, acceptance, verify, notes, docs and meta.

    Args:
        task: The task to render.
        tasks: Every task in the store, by id.
        options: The export options.
        doc_titles: Doc titles by id, for the task's links; none when omitted.

    Returns:
        The task as Markdown.
    """
    titles = doc_titles or {}
    blocks: list[list[str]] = [
        [f"# {task.id} {one_line(task.title)}"],
        table(("Field", "Value"), _field_rows(task, tasks, titles, options)),
    ]
    if task.description.strip():
        blocks.append(["## Description", "", demote_headings(task.description.strip(), 2)])
    if task.acceptance:
        mark = "x" if task.status is Status.done else " "
        blocks.append([
            "## Acceptance criteria",
            "",
            *(f"- [{mark}] {one_line(item)}" for item in task.acceptance),
        ])
    blocks.append(_verify_block(task))
    notes = _selected_notes(task, options.notes)
    if notes:
        blocks.append(["## Notes", "", *(f"- {note}" for note in notes)])
    if task.questions:
        blocks.append(["## Questions", "", *_question_lines(task)])
    if task.refs:
        blocks.append(["## References", "", *(f"- {code_span(ref)}" for ref in task.refs)])
    if task.docs:
        blocks.append([
            "## Linked docs",
            "",
            *(f"- {doc_id} {titles.get(doc_id, '')}".rstrip() for doc_id in task.docs),
        ])
    if options.include_meta and task.meta:
        rows = [(key, str(task.meta[key])) for key in sorted(task.meta)]
        blocks.append(["## Meta", "", *table(("Key", "Value"), rows)])
    return join_blocks(blocks)


def _linked_task_lines(
    doc_file: DocFile, tasks: Mapping[str, Task], options: ExportOptions
) -> list[str]:
    """Return the live status of a doc's linked tasks as checklist lines."""
    lines = [
        task_line(tasks[task_id], tasks)
        for task_id in sorted(doc_file.doc.tasks, key=id_sort_key)
        if task_id in tasks and options.shows(tasks[task_id])
    ]
    missing = [task_id for task_id in doc_file.doc.tasks if task_id not in tasks]
    lines.extend(f"- [ ] {task_id} (missing)" for task_id in missing)
    return lines


def _doc_section(doc_file: DocFile, level: int) -> list[str]:
    """Return a doc's heading, status line and body, its headings demoted under `level`."""
    doc = doc_file.doc
    body = strip_leading_title(doc_file.body, doc.title).strip()
    meta = f"> {doc.kind} · {doc.status} · updated {day(doc.updated_at)}"
    lines = [f"{'#' * level} {doc.id} {one_line(doc.title)}", "", meta]
    if body:
        lines.extend(["", demote_headings(body, level - 1)])
    return lines


def doc_markdown(
    doc_file: DocFile,
    tasks: Mapping[str, Task],
    options: ExportOptions,
    *,
    with_tasks: bool = False,
) -> str:
    """Return a doc, optionally followed by its linked tasks' live status.

    Args:
        doc_file: The doc to render.
        tasks: Every task in the store, by id.
        options: The export options.
        with_tasks: Whether to list the doc's linked tasks after it.

    Returns:
        The doc as Markdown.
    """
    blocks = [_doc_section(doc_file, 1)]
    if with_tasks:
        linked = _linked_task_lines(doc_file, tasks, options)
        if linked:
            blocks.append(["## Linked tasks", "", *linked])
    return join_blocks(blocks)


def plan_markdown(docs: list[DocFile], tasks: Mapping[str, Task], options: ExportOptions) -> str:
    """Return the combined plan: approved docs, the board, then open blockers.

    Args:
        docs: Every doc; only the approved ones are included.
        tasks: Every task in the store, by id.
        options: The export options.

    Returns:
        The plan as Markdown.
    """
    header = [f"# Plan — {options.project}", "", _summary_line(tasks, options)]
    blocks: list[list[str]] = [header]
    approved = [doc_file for doc_file in docs if doc_file.doc.status == "approved"]
    if approved:
        blocks.append(["## Documents"])
        blocks.extend(_doc_section(doc_file, 3) for doc_file in approved)
    groups = board_groups(tasks, options, level=3)
    if groups:
        blocks.append(["## Board"])
        blocks.extend(groups)
    open_tasks = {task_id: task for task_id, task in tasks.items() if task.status not in CLOSED}
    blocks.append(blocker_lines(open_tasks, options, title="## Open blockers"))
    return join_blocks(blocks)
