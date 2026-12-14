"""The markdown form of a run report: a draft review page for the owner, `tp store export run`.

Deterministic: every date comes from the store, so the same store gives the same page. Each part
of the report is a section, left out when empty; "Waiting now" always ends the page, so a
project can append its own sections after it.
"""

from ..run_report import RunReport
from .mdtext import join_blocks, minute, one_line, table

SHA_SHORT = 7


def _header(report: RunReport) -> list[str]:
    """Return the title and the line saying when and why the run started and stopped."""
    run = report.run
    title = f"# Run {run.id}" + (f" — {one_line(run.label)}" if run.label else "")
    parts = [f"started {minute(run.started_at)} by {run.actor}"]
    if run.ended_at is not None:
        parts.append(f"ended {minute(run.ended_at)}")
    else:
        parts.append("still open")
    if run.end_reason:
        parts.append(f"stopped: {one_line(run.end_reason)}")
    return [title, "", f"> {' · '.join(parts)}"]


def _closed(report: RunReport) -> list[str]:
    """Return the tasks the run closed, with where each landed."""
    if not report.closed:
        return []
    lines = []
    for item in report.closed:
        merged = ", ".join(sha[:SHA_SHORT] for sha in item.merged_in)
        suffix = f" — merged in {merged}" if merged else ""
        lines.append(f"- [x] {item.id} {one_line(item.title)}{suffix}")
    return ["## Closed", "", *lines]


def _simple(title: str, items: list[str]) -> list[str]:
    """Return a section listing `items`, or nothing when there are none."""
    return [title, "", *(f"- {item}" for item in items)] if items else []


def _signoffs(report: RunReport) -> list[str]:
    """Return the sign-offs recorded in the run as a table."""
    if not report.signoffs:
        return []
    rows = [
        (f"{item.task} {item.role}", f"{item.result} by {item.actor}") for item in report.signoffs
    ]
    return ["## Sign-offs", "", *table(("Task and role", "Result"), rows)]


def _questions(report: RunReport) -> list[str]:
    """Return the questions asked in the run, with their answers now."""
    lines = []
    for item in report.questions:
        answer = f"answered: {one_line(item.answer)}" if item.answer is not None else "**open**"
        lines.append(f"- {item.task} #{item.n} {one_line(item.text)} ({item.actor}) — {answer}")
    return ["## Questions", "", *lines] if lines else []


def _waiting(report: RunReport) -> list[str]:
    """Return what waits for a person now, or say nothing does."""
    waiting = report.waiting
    lines = ["## Waiting now", ""]
    if waiting is None:
        return [*lines, "Nothing."]
    entries = [f"- {task_id}: awaiting approval" for task_id in waiting.awaiting_approval]
    entries.extend(f"- {task_id}: needs a decision" for task_id in waiting.needs_decision)
    entries.extend(
        f"- {item.id}: blocked — {one_line(item.reason)}"
        for item in waiting.blocked
        if item.id not in waiting.needs_decision
    )
    return [*lines, *(entries or ["Nothing."])]


def run_markdown(report: RunReport) -> str:
    """Return the run report as a markdown review page.

    Args:
        report: The run's report.

    Returns:
        The page: one block per non-empty section, joined.
    """
    rounds = [f"{item.id}: {item.rounds} failed round(s)" for item in report.rounds]
    blocks = [
        _header(report),
        _closed(report),
        _simple("## Started", report.started),
        _simple("## Fix rounds", rounds),
        _signoffs(report),
        _questions(report),
        _simple("## Blocked on a decision", report.needs_decision),
        _simple("## Checkpoints added", report.checkpoints_added),
        _simple("## Skipped verifies", report.skipped_verifies),
        _waiting(report),
    ]
    return join_blocks([block for block in blocks if block])
