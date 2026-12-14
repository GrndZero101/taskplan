"""What happened in a run, read back from the events that carry its id: `tp run show`.

`run_report` walks the run's events once, in order, and sorts each into the report by its action:

- `start` → `started`; `done` → `closed` (a checkpoint's approval is a `done` too), with where the
  work landed on `main_ref` when git can tell; a `done` that added the `verify-skipped` tag →
  `skipped_verifies`;
- any event that raised `rounds` → `rounds`, the failed rounds counted in the run per task;
- `attest` → `signoffs`; `ask` → `questions`; a `block` setting `needs_decision` →
  `needs_decision`; an `add` of a checkpoint → `checkpoints_added`.

`waiting` is the store as it is now, whatever the run: checkpoints awaiting approval, tasks needing
a decision, and every blocked task. A question's answer is read from the task now, too.
"""

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from .commits import CommitIndex
from .gate import SKIPPED_TAG
from .models import Event, Kind, Run, Task
from .queries import BlockedItem, awaiting_approval, needs_decision, summarize


@dataclasses.dataclass(frozen=True)
class ClosedItem:
    """A task the run closed, and the main-line commits holding its work."""

    id: str
    title: str
    kind: str
    merged_in: list[str]


@dataclasses.dataclass(frozen=True)
class RoundItem:
    """A task and the fix rounds it failed during the run."""

    id: str
    rounds: int


@dataclasses.dataclass(frozen=True)
class SignoffItem:
    """A sign-off recorded during the run."""

    task: str
    role: str
    result: str
    actor: str


@dataclasses.dataclass(frozen=True)
class QuestionItem:
    """A question asked during the run, and its answer now, if any."""

    task: str
    n: int
    text: str
    actor: str
    answer: str | None


@dataclasses.dataclass(frozen=True)
class Waiting:
    """What waits for a person now."""

    awaiting_approval: list[str]
    needs_decision: list[str]
    blocked: list[BlockedItem]


@dataclasses.dataclass
class RunReport:
    """The JSON shape of `tp run show`."""

    run: Run
    started: list[str] = dataclasses.field(default_factory=list)
    closed: list[ClosedItem] = dataclasses.field(default_factory=list)
    rounds: list[RoundItem] = dataclasses.field(default_factory=list)
    signoffs: list[SignoffItem] = dataclasses.field(default_factory=list)
    questions: list[QuestionItem] = dataclasses.field(default_factory=list)
    needs_decision: list[str] = dataclasses.field(default_factory=list)
    checkpoints_added: list[str] = dataclasses.field(default_factory=list)
    skipped_verifies: list[str] = dataclasses.field(default_factory=list)
    waiting: Waiting | None = None


def _side(event: Event, name: str) -> dict[str, Any]:
    """Return an event's `before` or `after`, or an empty mapping."""
    value = event.before if name == "before" else event.after
    return value or {}


def _rounds_added(event: Event) -> int:
    """Return how many failed rounds an event added; 0 when it added none."""
    after = _side(event, "after")
    if "rounds" not in after:
        return 0
    added = (after.get("rounds") or 0) - (_side(event, "before").get("rounds") or 0)
    return max(added, 0)


def _closed(event: Event, tasks: Mapping[str, Task], index: CommitIndex | None) -> ClosedItem:
    """Return a closed task as the report lists it."""
    task = tasks.get(event.target)
    if task is None:
        return ClosedItem(id=event.target, title="(missing)", kind="", merged_in=[])
    merged = index.merged_in(task) if index is not None else []
    return ClosedItem(id=task.id, title=task.title, kind=str(task.kind), merged_in=merged)


def _question(event: Event, tasks: Mapping[str, Task]) -> QuestionItem | None:
    """Return the question an `ask` event recorded, with its answer now."""
    asked = _side(event, "after").get("questions") or []
    if not asked:
        return None
    last = asked[-1]
    task = tasks.get(event.target)
    current = task.questions[last["n"] - 1] if task and len(task.questions) >= last["n"] else None
    answer = current.answer if current is not None else None
    return QuestionItem(event.target, last["n"], last["text"], last["actor"], answer)


def _signoff(event: Event) -> SignoffItem | None:
    """Return the sign-off an `attest` event recorded."""
    recorded = _side(event, "after").get("attestations") or []
    if not recorded:
        return None
    last = recorded[-1]
    return SignoffItem(event.target, last["role"], last["result"], last["actor"])


def _skipped(event: Event) -> bool:
    """Return True for a `done` that added the `verify-skipped` tag."""
    before = _side(event, "before").get("tags") or []
    after = _side(event, "after").get("tags") or []
    return SKIPPED_TAG in after and SKIPPED_TAG not in before


def _add_unique(items: list[str], value: str) -> None:
    """Append `value` unless it is already there."""
    if value not in items:
        items.append(value)


def _on_done(
    report: RunReport, event: Event, tasks: Mapping[str, Task], index: CommitIndex | None
) -> None:
    """File a `done` event: the task closed, and whether its verify was skipped."""
    if event.target not in [item.id for item in report.closed]:
        report.closed.append(_closed(event, tasks, index))
    if _skipped(event):
        _add_unique(report.skipped_verifies, event.target)


def _sort_event(
    report: RunReport, event: Event, tasks: Mapping[str, Task], index: CommitIndex | None
) -> None:
    """File one event of the run under the parts of the report it belongs to."""
    action = event.action
    if action == "start":
        _add_unique(report.started, event.target)
    elif action == "done":
        _on_done(report, event, tasks, index)
    elif action == "attest":
        signoff = _signoff(event)
        report.signoffs.extend([signoff] if signoff else [])
    elif action == "ask":
        question = _question(event, tasks)
        report.questions.extend([question] if question else [])
    elif action == "block" and _side(event, "after").get("needs_decision") is True:
        _add_unique(report.needs_decision, event.target)
    elif action == "add" and _side(event, "after").get("kind") == Kind.checkpoint:
        _add_unique(report.checkpoints_added, event.target)


def _rounds(events: Sequence[Event]) -> list[RoundItem]:
    """Return the failed rounds each task gained in `events`, in first-failure order."""
    counted: dict[str, int] = {}
    for event in events:
        added = _rounds_added(event)
        if added:
            counted[event.target] = counted.get(event.target, 0) + added
    return [RoundItem(id=task_id, rounds=count) for task_id, count in counted.items()]


def run_report(
    run: Run, events: Sequence[Event], tasks: Mapping[str, Task], index: CommitIndex | None
) -> RunReport:
    """Return what happened in `run`, and what waits for a person now.

    Args:
        run: The run to report on.
        events: The audit events, oldest first; only those of `run` are used.
        tasks: Every task in the store, by id.
        index: The commits holding each task's work, or None when git could not say.

    Returns:
        The run's events sorted into the report, the failed rounds, and what waits now.
    """
    in_run = [event for event in events if event.run == run.id]
    report = RunReport(run=run)
    for event in in_run:
        _sort_event(report, event, tasks, index)
    report.rounds = _rounds(in_run)
    report.waiting = Waiting(
        awaiting_approval=awaiting_approval(tasks),
        needs_decision=needs_decision(tasks),
        blocked=summarize(tasks).blocked,
    )
    return report
