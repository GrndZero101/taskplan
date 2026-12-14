"""Rich renderables for the terminal, used only when `--json` is not set.

Task lists, one task in full, the status summary, docs, events and `tp store check` problems.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime

from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from ..config import Icons
from ..docs import DocFile
from ..graph import Problem
from ..models import Event, Question, Status, Task, VerifyResult, utc_now
from ..parked import is_parked
from ..queries import StatusSummary
from ..status_dates import dates_text
from ..transitions import children_of, is_ready, open_dependencies
from .progress import progress_line

STATUS_STYLE: dict[Status, str] = {
    Status.todo: "",
    Status.doing: "bold yellow",
    Status.blocked: "bold red",
    Status.done: "green",
    Status.cancelled: "dim",
}
# A parked task's status is todo; it is shown as this word instead, in this style.
PARKED = "parked"
PARKED_STYLE = "dim italic"


def status_text(status: Status) -> Text:
    """Return a status word in its colour.

    Args:
        status: The status to show.

    Returns:
        The status word, styled.
    """
    return Text(str(status), style=STATUS_STYLE[status])


def task_status_text(task: Task) -> Text:
    """Return a task's status word in its colour; `parked` for a parked task.

    Args:
        task: The task to show.

    Returns:
        The status word, styled.
    """
    if is_parked(task):
        return Text(PARKED, style=PARKED_STYLE)
    return status_text(task.status)


def parked_text(task: Task) -> str:
    """Return when and why a task was parked and where from; empty when it is not parked.

    Args:
        task: The task to read the parked record from.

    Returns:
        The record as one line, or an empty string.
    """
    record = task.parked
    if record is None:
        return ""
    reason = f" — {record.reason}" if record.reason else ""
    origin = f" · from {record.from_parent}" if record.from_parent else ""
    return f"{record.ts:%Y-%m-%d %H:%M} UTC{reason}{origin}"


def task_table(tasks: Iterable[Task], context: Mapping[str, Task]) -> Table:
    """Return one row per task: id, status, priority, kind, title, and a ready marker.

    Args:
        tasks: The tasks to list.
        context: Every task by id, which readiness is judged against.

    Returns:
        The table.
    """
    table = Table(show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("P", justify="right")
    table.add_column("Kind")
    table.add_column("Title", overflow="fold")
    table.add_column("Ready", justify="center")
    for task in tasks:
        ready = "*" if is_ready(task, context) else ""
        table.add_row(
            task.id, task_status_text(task), str(task.priority), str(task.kind), task.title, ready
        )
    return table


def _field_rows(
    task: Task, context: Mapping[str, Task], merged_in: list[str] | None, now: datetime
) -> list[tuple[str, str]]:
    """Return the label and value of each populated field of a task, for `tp task show`."""
    rows = [
        ("Kind", str(task.kind)),
        ("Status", PARKED if is_parked(task) else str(task.status)),
        ("Priority", str(task.priority)),
        ("Dates", dates_text(task, now)),
    ]
    optional = {
        "Owner": "human" if task.owner is not None else "",
        "Parked": parked_text(task),
        "Parent": task.parent,
        "Depends on": ", ".join(task.depends_on),
        "Waiting on": ", ".join(open_dependencies(task, context)),
        "Replaced by": ", ".join(task.replaced_by),
        "Children": ", ".join(child.id for child in children_of(task.id, context)),
        "Verify": task.verify,
        "Blocked": task.blocked_reason,
        "Commit": task.commit,
        "Branch": task.branch,
        "Merged in": ", ".join(merged_in or []),
        "Approved": approval_text(task),
        "Sign-offs": signoff_text(task),
        "Rounds": str(task.rounds) if task.rounds else "",
        "Docs": ", ".join(task.docs),
        "Refs": ", ".join(task.refs),
        "Files": ", ".join(task.files),
        "Tags": ", ".join(task.tags),
    }
    rows.extend((label, value) for label, value in optional.items() if value)
    return rows


def questions_text(task: Task) -> str:
    """Return each question with its answer, or `(open)`, one per line.

    Args:
        task: The task whose questions to show.

    Returns:
        The questions as text; empty when there are none.
    """
    lines: list[str] = []
    for question in task.questions:
        lines.append(f"{question.n}. {question.text}{_answer_suffix(question)}")
        lines.extend(_option_lines(question))
    return "\n".join(lines)


def _answer_suffix(question: Question) -> str:
    """Return what follows a question: its answer, `(with the agent)`, or `(open)`."""
    if question.answer is not None:
        return f" — {question.answer}"
    if question.delegated is not None:
        return " (with the agent)"
    if question.mode is not None:
        return f" (open, {question.mode})"
    return " (open)"


def _option_lines(question: Question) -> list[str]:
    """Return a decision's options, one per line, marking the recommended one and the choice."""
    chosen = question.resolution.choice if question.resolution is not None else None
    lines: list[str] = []
    for option in question.options:
        line = f"   {option.key}) {option.label}"
        if option.cost:
            line = f"{line} — {option.cost}"
        marks = []
        if option.key == question.recommended:
            marks.append("recommended")
        if option.key == chosen:
            marks.append("chosen")
        if marks:
            line = f"{line}  [{', '.join(marks)}]"
        lines.append(line)
    return lines


def signoff_text(task: Task) -> str:
    """Return each sign-off as `role result by actor`, oldest first; empty when there is none.

    Args:
        task: The task whose sign-offs to show.

    Returns:
        The sign-offs, joined with `; `.
    """
    return "; ".join(f"{item.role} {item.result} by {item.actor}" for item in task.attestations)


def approval_text(task: Task) -> str:
    """Return who approved a checkpoint, when, and their note; empty when it has no approval.

    Args:
        task: The task to read the approval from.

    Returns:
        The approval as one line, or an empty string.
    """
    approval = task.approval
    if approval is None:
        return ""
    who = approval.git_user or approval.actor
    note = f" — {approval.note}" if approval.note else ""
    return f"by {who} at {approval.ts:%Y-%m-%d %H:%M} UTC{note}"


def _output_text(result: VerifyResult) -> str:
    """Return a verify result's output tail, or where the output went instead."""
    if result.output_tail:
        return result.output_tail
    if result.output_file:
        return f"output in {result.output_file}"
    return "output not kept" if result.output_dropped else ""


def task_detail(
    task: Task,
    context: Mapping[str, Task],
    merged_in: list[str] | None = None,
    now: datetime | None = None,
) -> RenderableType:
    """Return one task in full: fields, description, acceptance, notes and the last verify.

    `merged_in` is the main-line commits holding the task's work, when they were looked up.

    Args:
        task: The task to show.
        context: Every task by id, for its children and open dependencies.
        merged_in: The main-line commits holding the task's work, or `None` when not looked up.
        now: The time the dates line measures ages to; the current time when `None`.

    Returns:
        The renderable for `tp task show`.
    """
    fields = Table(show_header=False, show_edge=False, pad_edge=False)
    fields.add_column("Field", style="bold")
    fields.add_column("Value", overflow="fold")
    for label, value in _field_rows(task, context, merged_in, now or utc_now()):
        fields.add_row(label, value)
    parts: list[RenderableType] = [Text(f"{task.id} {task.title}", style="bold"), fields]
    if task.description:
        parts.extend([
            Text("\nDescription", style="bold"),
            Markdown(task.description, hyperlinks=False),
        ])
    if task.acceptance:
        mark = "x" if task.status is Status.done else " "
        lines = "\n".join(f"[{mark}] {item}" for item in task.acceptance)
        parts.extend([Text("\nAcceptance", style="bold"), Text(lines)])
    if task.notes:
        lines = "\n".join(f"{note.ts:%Y-%m-%d %H:%M} {note.text}" for note in task.notes)
        parts.extend([Text("\nNotes", style="bold"), Text(lines)])
    if task.questions:
        parts.extend([Text("\nQuestions", style="bold"), Text(questions_text(task))])
    if task.last_verify is not None:
        result = task.last_verify
        verdict = "passed" if result.passed else "FAILED"
        summary = f"{verdict} (exit {result.exit_code}, {result.duration_s:g}s, {result.ts:%Y-%m-%d %H:%M})"
        parts.extend([
            Text("\nLast verify", style="bold"),
            Text(summary),
            Text(_output_text(result), style="dim"),
        ])
    return Group(*parts)


def status_view(summary: StatusSummary, icons: Icons = Icons.unicode) -> RenderableType:
    """Return the status summary: progress, counts, what is in progress, next, and blockers.

    Args:
        summary: The figures to show.
        icons: The icon set for the progress line.

    Returns:
        The renderable for `tp status`.
    """
    counts = " · ".join(f"{count} {name}" for name, count in summary.counts.items() if count)
    lines = [
        Text(f"{summary.total} tasks" + (f" · {counts}" if counts else ""), style="bold"),
        Text(f"doing: {', '.join(summary.doing) or '-'}"),
        Text(f"ready: {summary.ready}" + (f" · next: {summary.next}" if summary.next else "")),
    ]
    if summary.unreconciled:
        count = len(summary.unreconciled)
        guard = f"reconcile first: {count} open item(s) have no milestone; run tp plan reconcile"
        lines.append(Text(guard, style="bold magenta"))
    lines.extend(Text(f"blocked {item.id}: {item.reason}", style="red") for item in summary.blocked)
    if summary.parked:
        aside = f"parked: {len(summary.parked)} · tp task list --parked"
        lines.append(Text(aside, style=PARKED_STYLE))
    lines.extend(_waiting_lines(summary))
    if summary.progress is not None:
        lines.insert(0, progress_line(summary.progress, icons))
    return Group(*lines)


def _waiting_lines(summary: StatusSummary) -> list[Text]:
    """Return the lines of what waits on a person, a sign-off or another project."""
    lines: list[Text] = []
    if summary.awaiting_approval:
        awaiting = ", ".join(summary.awaiting_approval)
        lines.append(Text(f"awaiting approval: {awaiting}", style="bold magenta"))
    if summary.needs_decision:
        deciding = ", ".join(summary.needs_decision)
        lines.append(Text(f"needs a decision: {deciding}", style="bold magenta"))
    if summary.human_owned:
        yours = ", ".join(summary.human_owned)
        lines.append(Text(f"yours: {len(summary.human_owned)} ({yours})", style="bold magenta"))
    if summary.decisions_waiting:
        line = f"decisions: {summary.decisions_waiting} waiting ({summary.decisions_blocking} blocking)"
        lines.append(Text(f"{line} · tp question decisions", style="bold yellow"))
    if summary.open_questions:
        lines.append(Text(f"open questions: {summary.open_questions}"))
    if summary.awaiting_signoff:
        waiting = ", ".join(summary.awaiting_signoff)
        lines.append(Text(f"awaiting sign-off: {waiting}", style="magenta"))
    for task_id, waits in summary.waiting_on_projects.items():
        lines.append(Text(f"waiting {task_id} on {', '.join(waits)}", style="yellow"))
    return lines


def doc_table(docs: Iterable[DocFile]) -> Table:
    """Return one row per doc: id, kind, status, title and linked tasks.

    Args:
        docs: The docs to list.

    Returns:
        The table.
    """
    table = Table(show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Kind")
    table.add_column("Status")
    table.add_column("Title", overflow="fold")
    table.add_column("Tasks", overflow="fold")
    for doc_file in docs:
        doc = doc_file.doc
        table.add_row(doc.id, str(doc.kind), str(doc.status), doc.title, ", ".join(doc.tasks))
    return table


def event_table(events: Iterable[Event]) -> Table:
    """Return one row per event: time, actor, action and target.

    Args:
        events: The events to list.

    Returns:
        The table.
    """
    table = Table(show_edge=False, pad_edge=False)
    table.add_column("Time", no_wrap=True)
    table.add_column("Actor")
    table.add_column("Action")
    table.add_column("Target", style="bold")
    for event in events:
        table.add_row(f"{event.ts:%Y-%m-%d %H:%M:%S}", event.actor, event.action, event.target)
    return table


def problem_table(problems: Iterable[Problem]) -> Table:
    """Return one row per problem `tp store check` found.

    Args:
        problems: The problems to list.

    Returns:
        The table.
    """
    table = Table(show_edge=False, pad_edge=False)
    table.add_column("Problem", style="red")
    table.add_column("Target", style="bold")
    table.add_column("Detail", overflow="fold")
    for problem in problems:
        table.add_row(problem.code, problem.target, problem.message)
    return table
