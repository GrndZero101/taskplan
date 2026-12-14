"""After an action: where Mine's cursor goes, what the action freed, and the note that says so.

No Textual. The flow, as `TpApp` runs it: before a request runs, the app keeps Mine's "Yours now"
keys (`now_keys`) and the acted project's `ready_ids`. When it finishes, the app re-reads the
project and builds the note: `outcome_note` from the acted id (`acted_id`), its verb (`verb_of`),
whether a verify passed (`verified`) and what the action `freed` (the project's ready set after,
less the one before). Then, only when `should_advance` (the action came from Mine, its type is in
`REMOVES`, Mine is still in front, and its cursor is still on the acted row), `advance_over`
names the row that took the acted row's place, and Mine's cursor lands there. It works over the
rows Mine shows, which the find bar may narrow: `advance_to` over the "Yours now" rows shown before
and after, else the first row shown.
"""

from collections.abc import Sequence

from .. import actions
from ..models import Task
from ..transitions import is_ready
from .data import ProjectSnapshot, Snapshot
from .keys import Tab

# The requests that take the item out of the owner's list, after which Mine advances.
REMOVES: frozenset[type] = frozenset({
    actions.Approve,
    actions.Done,
    actions.Answer,
    actions.Unblock,
    actions.FixDependency,
})
# The verb of each request whose note needs nothing from the request itself.
_VERBS: dict[type, str] = {
    actions.Done: "done",
    actions.Approve: "approved",
    actions.Unblock: "unblocked",
    actions.FixDependency: "fixed",
    actions.AddNote: "noted",
    actions.Focus: "focused",
    actions.Unfocus: "unfocused",
}
CHECK = "✓"
FREED_SHOWN = 3  # ids the note names before `+N`


def now_keys(snapshot: Snapshot) -> list[str]:
    """Return the qualified ids of Mine's "Yours now" rows, in order.

    Args:
        snapshot: The loaded projects.

    Returns:
        The ids of the merged queue's "now" items.
    """
    return [item.id for item in snapshot.queue.now]


def advance_to(before: list[str], after: list[str], acted: str) -> str | None:
    """Return the "Yours now" key that took `acted`'s place after an action.

    Args:
        before: The "Yours now" keys before the action, in order.
        after: The "Yours now" keys after it, in order.
        acted: The key acted on.

    Returns:
        `acted` itself when it is still in `after`; else the next key of `before` still in
        `after`; else the last of `after`; None when `after` is empty or `acted` was never there.
    """
    if acted in after:
        return acted
    if acted not in before or not after:
        return None
    for key in before[before.index(acted) + 1 :]:
        if key in after:
            return key
    return after[-1]


def advance_over(
    before: Sequence[str], after: Sequence[str], acted: str, shown: Sequence[str]
) -> str | None:
    """Return the row Mine's cursor lands on after an action, over the rows the find bar shows.

    Args:
        before: The "Yours now" keys Mine showed before the action, in order.
        after: The "Yours now" keys after it, in order, shown or not.
        acted: The key acted on.
        shown: The keys of the rows Mine shows after it, headings left out, in order.

    Returns:
        `advance_to` over the shown rows; when no "Yours now" row is left shown, the first row
        shown; None when `acted` was never shown in "Yours now", or no row is shown.
    """
    kept = set(shown)
    after_shown = [key for key in after if key in kept]
    target = advance_to(list(before), after_shown, acted)
    if target is None and acted in before and not after_shown and shown:
        return shown[0]
    return target


def ready_ids(project: ProjectSnapshot) -> frozenset[str]:
    """Return the ids of the project's tasks an agent may start now.

    Args:
        project: The project as loaded.

    Returns:
        Each task `transitions.is_ready` with the project's held tasks.
    """
    ready = [
        task.id for task in project.tasks.values() if is_ready(task, project.tasks, project.held)
    ]
    return frozenset(ready)


def freed(before: frozenset[str], after: frozenset[str]) -> list[str]:
    """Return the ids that became ready.

    Args:
        before: The ready ids before the action.
        after: The ready ids after the project was read again.

    Returns:
        `after - before`, sorted.
    """
    return sorted(after - before)


def _freed_part(freed_ids: list[str]) -> str:
    """Return `freed T-0032 for an agent`, or up to three ids then `+N` `for agents`."""
    shown = ", ".join(freed_ids[:FREED_SHOWN])
    rest = len(freed_ids) - FREED_SHOWN
    more = f" +{rest}" if rest > 0 else ""
    whom = "an agent" if len(freed_ids) == 1 else "agents"
    return f"freed {shown}{more} for {whom}"


def outcome_note(qualified: str, verb: str, verified: bool, freed_ids: list[str]) -> str:  # noqa: FBT001 - a fact, not a switch
    """Return the note after an action that went through.

    Args:
        qualified: The acted task's qualified id.
        verb: What was done, such as `done` or `approved`.
        verified: Whether a verify command ran and passed.
        freed_ids: The project's tasks that became ready, sorted.

    Returns:
        Such as `✓ platform:T-0031 done · verify passed · freed T-0032 for an agent`; the verify part
        only when `verified`, the freed part only when something was freed.
    """
    parts = [f"{CHECK} {qualified} {verb}"]
    if verified:
        parts.append("verify passed")
    if freed_ids:
        parts.append(_freed_part(freed_ids))
    return " · ".join(parts)


def acted_id(request: actions.Request) -> str:
    """Return the qualified id a request acts on.

    Args:
        request: The request run.

    Returns:
        `project:ID`; for a focus or unfocus, each milestone's, space-separated.
    """
    if isinstance(request, actions.Focus | actions.Unfocus):
        return " ".join(actions.qualified(request.project, one) for one in request.ids)
    return actions.qualified(request.project, request.task)


def _decided(request: actions.Decide) -> str:
    """Return what settling a decision did: the choice, the recommendation, or the hand-off."""
    if request.agent:
        return f"handed Q{request.number} to the agent"
    if request.recommended:
        return f"decided Q{request.number} as recommended"
    return f"decided Q{request.number}: {request.choice}"


def verb_of(request: actions.Request) -> str:
    """Return what a request did, as the note says it.

    Args:
        request: The request run.

    Returns:
        Such as `done`, `approved`, `answered Q1` or `priority 2`.
    """
    if isinstance(request, actions.Answer):
        return f"answered Q{request.number}"
    if isinstance(request, actions.Decide):
        return _decided(request)
    if isinstance(request, actions.SetPriority):
        return f"priority {request.priority}"
    return _VERBS[type(request)]


def verified(request: actions.Request, result: object) -> bool:
    """Return whether running `request` ran a verify command that passed.

    Args:
        request: The request run, which went through.
        result: What it returned: the changed task, or the milestones a focus changed.

    Returns:
        True for a done or approve of a task with a verify command: the gate ran it, and it
        passed, or the request would have been refused.
    """
    if not isinstance(request, actions.Done | actions.Approve):
        return False
    return isinstance(result, Task) and bool(result.verify)


def should_advance(
    origin: Tab | None, request: actions.Request, mode: str, cursor: str | None
) -> bool:
    """Return whether Mine's cursor moves after `request` finished.

    Args:
        origin: The tab the action came from; None when no tab was in front.
        request: The request run.
        mode: The mode in front now, when it finished.
        cursor: The key under Mine's cursor when it finished, before the re-read.

    Returns:
        True only when it came from Mine, took its item out of the owner's list, Mine is still in
        front, and its cursor is still on the acted row: the cursor never moves on a tab the owner
        did not act on or left, nor off a row the owner moved to while the action ran.
    """
    if origin is not Tab.mine or type(request) not in REMOVES:
        return False
    return mode == Tab.mine.value and cursor == acted_id(request)
