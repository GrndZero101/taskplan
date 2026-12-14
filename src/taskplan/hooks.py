"""The Claude Code hooks built into `tp`: the session brief and the Stop gate.

`session_brief` renders what lands in Claude's context on startup, resume and after compaction:
status counts, the focused milestones, the doing task with its acceptance criteria and last
notes, the next ready task, blockers, checkpoints awaiting approval and the owner's own tasks,
capped at `BRIEF_LIMIT` characters.

`stop_decision` decides whether Claude may stop. It blocks while ready or doing tasks remain,
but only `max_blocks` times in a row. A checkpoint is never remaining work, nor is a task the owner
must do, even one they are doing: when only checkpoints await a person's approval, blocked tasks a
decision, or the owner's own tasks the owner, the stop is allowed and the message names them. The block
count lives in `.plan/.hookstate` and resets whenever Claude stops on its own (`stop_hook_active`
false) or is allowed to stop. Claude Code's Stop hook contract: exit 2 blocks the stop and feeds
stderr back to Claude; exit 0 allows it, and a `systemMessage` in JSON on stdout is shown to the
user, which is how an allowed stop names the checkpoints awaiting approval.
"""

import dataclasses
import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from loguru import logger

from .decision_feed import build_feed
from .models import DecisionMode, Event, Owner, Status, Task
from .queries import awaiting_approval, human_owned, needs_decision, ready_tasks, summarize
from .render.mdtext import code_span, minute, one_line
from .store import atomic_write_text
from .transitions import effective_owner
from .tree import MilestoneNode, TreeOptions, build_tree

BRIEF_LIMIT = 2000
BRIEF_NOTES = 3
# Orphans named in the brief's reconcile order.
BRIEF_ORPHANS = 10
# Tasks held by waits on other projects listed in the brief before it says how many more.
BRIEF_WAITING = 3
TRUNCATED = "\n…(truncated; run `tp status` for the rest)\n"


def _doing_lines(task: Task) -> list[str]:
    """Return the doing task's heading, verify command, refs, acceptance criteria, last notes."""
    lines = ["", f"### Doing: {task.id} {one_line(task.title)}"]
    if task.verify:
        lines.append(f"verify: {code_span(task.verify)}")
    if task.refs:
        lines.append("Read: " + ", ".join(code_span(ref) for ref in task.refs))
    if task.acceptance:
        lines.extend(["Acceptance:", *(f"- [ ] {one_line(item)}" for item in task.acceptance)])
    if task.notes:
        notes = task.notes[-BRIEF_NOTES:]
        lines.extend([
            "Last notes:",
            *(f"- {minute(note.ts)} — {one_line(note.text)}" for note in notes),
        ])
    return lines


def _waiting_lines(waiting: Mapping[str, list[str]]) -> list[str]:
    """Return the tasks held by waits on other projects, at most `BRIEF_WAITING` of them."""
    if not waiting:
        return []
    shown = list(waiting.items())[:BRIEF_WAITING]
    lines = ["", "### Waiting on other projects"]
    lines.extend(f"- {task_id}: {', '.join(waits)}" for task_id, waits in shown)
    if len(waiting) > BRIEF_WAITING:
        lines.append(f"- and {len(waiting) - BRIEF_WAITING} more: `tp status`")
    return lines


def _focus_line(node: MilestoneNode) -> str:
    """Return one focused milestone: progress, the agent's ready, the owner's, scope growth."""
    parts = [f"- {node.id} {one_line(node.title)} ({node.progress.done}/{node.progress.total})"]
    if node.health.ready:
        parts.append(f"agent ready {node.health.ready}")
    if node.health.human:
        parts.append(f"yours {node.health.human}")
    if node.scope is not None and node.scope.added_since is not None:
        parts.append(f"+{node.scope.added_since} since focus")
    return " · ".join(parts)


def _focus_lines(
    tasks: Mapping[str, Task], events: Sequence[Event], waiting: Mapping[str, list[str]]
) -> list[str]:
    """Return the focused milestones, the owner's signal of what they want finished."""
    tree = build_tree(tasks, events, waiting, TreeOptions(focus_only=True))
    if not tree.milestones:
        return []
    return ["", "### Focus", *(_focus_line(node) for node in tree.milestones)]


def _yours_lines(tasks: Mapping[str, Task], yours: list[str]) -> list[str]:
    """Return the open tasks the owner must do now, each with its milestone, and doing marked."""
    if not yours:
        return []
    lines = ["", "### Yours"]
    for task_id in yours:
        task = tasks[task_id]
        marks = [
            mark for mark in (task.parent, "doing" if task.status is Status.doing else None) if mark
        ]
        suffix = f" ({', '.join(marks)})" if marks else ""
        lines.append(f"- {task_id} {one_line(task.title)}{suffix}")
    lines.append("The owner does these; do not start them unless asked.")
    return lines


def _agent_doing(tasks: Mapping[str, Task], doing: list[str]) -> list[str]:
    """Return the doing tasks that are the agent's: a doing task of the owner's is theirs."""
    return [task_id for task_id in doing if effective_owner(tasks[task_id]) is Owner.agent]


def _reconcile_lines(orphan_ids: Sequence[str]) -> list[str]:
    """Return the order to reconcile first, naming at most `BRIEF_ORPHANS` of the orphans."""
    if not orphan_ids:
        return []
    more = ", …" if len(orphan_ids) > BRIEF_ORPHANS else ""
    shown = ", ".join(orphan_ids[:BRIEF_ORPHANS])
    return [
        "",
        "### Reconcile first",
        f"{len(orphan_ids)} open item(s) have no milestone: {shown}{more}.",
        "Run `tp plan reconcile` and move each one (taskplan skill: reference/reconcile.md); "
        "`tp task next` refuses until then.",
    ]


def _decision_lines(tasks: Mapping[str, Task], waiting: int) -> list[str]:
    """Return the brief's Decisions section: how many wait, the blocking ones named, what to do."""
    if not waiting:
        return []
    blocking = [entry for entry in build_feed(tasks) if entry.mode is DecisionMode.blocking]
    lines = ["", "### Decisions", f"{waiting} waiting on the owner: `tp question decisions`."]
    lines.extend(
        f"- blocking: {entry.id} #{entry.n} {one_line(entry.question)}" for entry in blocking
    )
    if blocking:
        lines.append(
            "Offer the blocking ones as multiple choice now (taskplan skill: reference/owner.md)."
        )
    else:
        lines.append("Serve them as multiple choice when the owner asks for their decisions.")
    return lines


def session_brief(
    tasks: Mapping[str, Task],
    limit: int = BRIEF_LIMIT,
    waiting: Mapping[str, list[str]] | None = None,
    events: Sequence[Event] = (),
    *,
    orphans: Sequence[str] = (),
) -> str:
    """Return the compact markdown brief for the SessionStart hook, at most `limit` characters.

    `waiting` maps each task held by waits on other projects to those waits, described; `events`
    are the store's, for the scope growth of focused milestones.

    Args:
        tasks: Every task by id.
        limit: The most characters the brief may have; a longer one is cut and marked.
        waiting: Each held task's id mapped to its described waits, if any.
        events: The store's events, for the scope growth of focused milestones.
        orphans: Ids of open items with no milestone, when the project requires one for all.

    Returns:
        The markdown brief, ending in a newline.
    """
    summary = summarize(tasks, waiting=waiting)
    counts = " · ".join(f"{count} {name}" for name, count in summary.counts.items() if count)
    lines = [
        "## Task plan (tp)",
        f"{summary.total} tasks"
        + (f" · {counts}" if counts else "")
        + f" · ready: {summary.ready}",
    ]
    lines.extend(_reconcile_lines(orphans))
    lines.extend(_focus_lines(tasks, events, waiting or {}))
    for task_id in _agent_doing(tasks, summary.doing):
        lines.extend(_doing_lines(tasks[task_id]))
    ready = ready_tasks(tasks, held=frozenset(waiting or {}))
    if ready:
        lines.extend([
            "",
            f"### Next ready: {ready[0].id} {one_line(ready[0].title)} (P{ready[0].priority})",
        ])
    if summary.blocked:
        lines.extend([
            "",
            "### Blocked",
            *(f"- {item.id}: {one_line(item.reason)}" for item in summary.blocked),
        ])
    lines.extend(_waiting_lines(summary.waiting_on_projects))
    lines.extend(_decision_lines(tasks, summary.decisions_waiting))
    if summary.needs_decision:
        lines.extend([
            "",
            "### Needs a decision",
            *(f"- {tid} {one_line(tasks[tid].title)}" for tid in summary.needs_decision),
            "The owner answers these with `tp question answer ID N TEXT`; do not unblock them.",
        ])
    if summary.awaiting_approval:
        lines.extend([
            "",
            "### Awaiting approval",
            *(f"- {cid} {one_line(tasks[cid].title)}" for cid in summary.awaiting_approval),
            "A person closes these with `tp task approve ID`; do not work around them.",
        ])
    lines.extend(_yours_lines(tasks, summary.human_owned))
    lines.extend([
        "",
        "Loop: resume a doing task above, else `tp task next --start --brief` → implement → "
        "`tp task verify ID` → commit with `tp task trailer ID` → `tp task done ID --fold-plan` → its `next`.",
    ])
    text = "\n".join(lines) + "\n"
    if len(text) <= limit:
        return text
    return text[: limit - len(TRUNCATED)].rstrip() + TRUNCATED


def merge_driver_note(missing: Sequence[str]) -> str:
    """Return the brief's line on merge drivers `.gitattributes` names but the clone lacks.

    Args:
        missing: The names of the missing drivers, e.g. `tp-tasks`.

    Returns:
        One line after a blank one, or an empty string when none is missing.
    """
    if not missing:
        return ""
    drivers = "driver" if len(missing) == 1 else "drivers"
    return (
        f"\nThis clone lacks the merge {drivers} {', '.join(missing)} that .gitattributes names, "
        "so git merges .plan/ as text and conflicts; run `tp init` to set it up.\n"
    )


@dataclasses.dataclass
class HookState:
    """What the Stop hook remembers between calls."""

    consecutive_blocks: int = 0


def read_hook_state(path: Path) -> HookState:
    """Return the saved hook state, or a fresh one when the file is missing or unreadable.

    Args:
        path: The state file.

    Returns:
        The saved state, or a fresh `HookState` when there is none to read.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return HookState(consecutive_blocks=int(data.get("consecutive_blocks", 0)))
    except FileNotFoundError:
        return HookState()
    except (ValueError, TypeError, AttributeError) as exc:
        logger.warning("ignoring unreadable hook state {}: {}", path, exc)
        return HookState()


def write_hook_state(path: Path, state: HookState) -> None:
    """Save the hook state.

    Args:
        path: The state file.
        state: The state to write.
    """
    atomic_write_text(path, json.dumps(dataclasses.asdict(state)) + "\n")


@dataclasses.dataclass(frozen=True)
class StopDecision:
    """Whether Claude may stop, why, and the state to save."""

    allow: bool
    message: str
    state: HookState
    awaiting_approval: tuple[str, ...] = ()
    needs_decision: tuple[str, ...] = ()
    human_owned: tuple[str, ...] = ()

    def waits_for_a_person(self) -> bool:
        """Return True when the stop names work only a person can move on.

        Returns:
            `True` when work awaits approval, needs a decision or is the owner's.
        """
        return bool(self.awaiting_approval or self.needs_decision or self.human_owned)


def _idle_decision(tasks: Mapping[str, Task], held: Collection[str]) -> StopDecision:
    """Return the decision to allow a stop with no ready or doing task, naming what waits."""
    awaiting = tuple(awaiting_approval(tasks))
    deciding = tuple(needs_decision(tasks))
    yours = tuple(human_owned(tasks, held))
    message = "no ready or doing tasks remain"
    if awaiting:
        message += f"; awaiting approval: {', '.join(awaiting)} (`tp task approve ID`)"
    if deciding:
        message += f"; needs a decision: {', '.join(deciding)} (`tp question answer ID N TEXT`)"
    if yours:
        message += f"; yours: {', '.join(yours)} (the owner does these)"
    return StopDecision(
        allow=True,
        message=message,
        state=HookState(),
        awaiting_approval=awaiting,
        needs_decision=deciding,
        human_owned=yours,
    )


@dataclasses.dataclass(frozen=True)
class StopContext:
    """What else holds work at a stop: tasks waiting on other projects, and orphans."""

    held: frozenset[str] = frozenset()
    orphans: tuple[str, ...] = ()


def _orphan_decision(count: int, blocks: int, max_blocks: int) -> StopDecision:
    """Return the decision for `count` orphans: a block, unless `max_blocks` were already made."""
    if blocks >= max_blocks:
        message = f"{count} open item(s) have no milestone, but the stop was blocked {blocks} times in a row; allowing it"
        return StopDecision(allow=True, message=message, state=HookState())
    message = f"{count} open item(s) have no milestone; run tp plan reconcile and move them before other work."
    return StopDecision(
        allow=False, message=message, state=HookState(consecutive_blocks=blocks + 1)
    )


def stop_decision(
    tasks: Mapping[str, Task],
    *,
    stop_hook_active: bool,
    state: HookState,
    max_blocks: int,
    context: StopContext = StopContext(),
) -> StopDecision:
    """Decide whether to let Claude stop.

    Block while ready or doing tasks remain, unless this stop was already blocked `max_blocks`
    times in a row. Everything left being blocked, or awaiting approval, or nothing left at all,
    allows the stop. A task in `context.held` waits on another project, so is not ready.

    Args:
        tasks: Every task by id.
        stop_hook_active: Whether this stop follows one the hook already blocked.
        state: The saved hook state, with the count of blocks in a row.
        max_blocks: How many blocks in a row before the stop is allowed anyway.
        context: What else holds work: `held`, ids of tasks that wait on another project, and
            `orphans`, ids of open items with no milestone; any orphan blocks the stop, ahead
            of the ready and doing tasks.

    Returns:
        Whether to allow the stop, the message, and the state to save.
    """
    doing = [
        task.id
        for task in tasks.values()
        if task.status is Status.doing and effective_owner(task) is Owner.agent
    ]
    ready = [task.id for task in ready_tasks(tasks, held=context.held)]
    remaining = len(doing) + len(ready)
    blocks = state.consecutive_blocks if stop_hook_active else 0
    if context.orphans:
        return _orphan_decision(len(context.orphans), blocks, max_blocks)
    if remaining == 0:
        return _idle_decision(tasks, context.held)
    if blocks >= max_blocks:
        message = f"{remaining} tasks remain, but the stop was blocked {blocks} times in a row; allowing it"
        return StopDecision(allow=True, message=message, state=HookState())
    focus = f"continue {doing[0]}" if doing else f"next is {ready[0]}"
    message = (
        f"{remaining} tasks remain ({focus}); run `tp task next`. "
        "If you are stuck, `tp task block ID --reason ...` and move on."
    )
    return StopDecision(
        allow=False, message=message, state=HookState(consecutive_blocks=blocks + 1)
    )
