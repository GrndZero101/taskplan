"""Sign-offs a task needs before it closes, and recording one with `tp task attest`.

Rules in `.plan/config.toml` name the roles a tag needs:

    [[signoff_rules]]
    tag = "calc"
    roles = ["rederive", "review"]

A task needs a passing sign-off from every role of every rule whose tag it carries
(`required_roles`), counting the tags `tp task done` is about to add from the path rules. For each role
the latest attestation counts (`latest_by_role`), and its state is one of:

- `missing`: no attestation for the role;
- `failed`: the latest one failed;
- `stale`: it passed, but a file outside `.plan/` now differs from the commit it saw (`head`), so
  the work changed after the review (`changes.changed_since`, one git call per distinct commit);
- `ok`: it passed and is current.

`role_states` computes them; `pending_roles` is the git-free view `tp status` uses, which cannot
see staleness. `attest` records one: the task must be doing, and its actor must not be the one who
started it (the latest `start` event), so a builder does not review its own work. `TP_ACTOR` is set
by the caller: this keeps an honest script honest and proves nothing more.
"""

import dataclasses
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .changes import changed_since, repository
from .errors import ErrorCode, TpError
from .gitinfo import Runner
from .models import Attestation, Event, Kind, Status, Task
from .store import Transaction

STATES = ("missing", "failed", "stale", "ok")


class SignoffRule(BaseModel):
    """One `[[signoff_rules]]` entry: a tag, and the roles a task carrying it needs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tag: str = Field(min_length=1)
    roles: list[str] = Field(min_length=1)


@dataclasses.dataclass(frozen=True)
class RoleState:
    """One required role and where its sign-off stands."""

    role: str
    state: str


def applies_to(task: Task) -> bool:
    """Return True for a task sign-offs apply to: not a milestone or a checkpoint.

    Args:
        task: The task to check.

    Returns:
        True unless `task` is a milestone or a checkpoint.
    """
    return task.kind not in {Kind.milestone, Kind.checkpoint}


def required_roles(tags: Sequence[str], rules: Sequence[SignoffRule]) -> list[str]:
    """Return the roles the `tags` need, in rule order, each once.

    Args:
        tags: The tags to look up.
        rules: The sign-off rules that say which tag needs which roles.

    Returns:
        The required roles, without repeats.
    """
    roles: list[str] = []
    for rule in rules:
        if rule.tag not in tags:
            continue
        roles.extend(role for role in rule.roles if role not in roles)
    return roles


def latest_by_role(task: Task) -> dict[str, Attestation]:
    """Return each role's latest attestation on `task`.

    Args:
        task: The task whose attestations are read.

    Returns:
        The latest attestation, by role.
    """
    latest: dict[str, Attestation] = {}
    for attestation in task.attestations:
        latest[attestation.role] = attestation
    return latest


def pending_roles(task: Task, rules: Sequence[SignoffRule]) -> list[str]:
    """Return the required roles whose latest sign-off is missing or failed; git is not read.

    Args:
        task: The task to check.
        rules: The sign-off rules that say which tags need which roles.

    Returns:
        The roles still to sign off, in rule order.
    """
    latest = latest_by_role(task)
    pending: list[str] = []
    for role in required_roles(task.tags, rules):
        found = latest.get(role)
        if found is None or not found.passed:
            pending.append(role)
    return pending


@dataclasses.dataclass
class StaleCheck:
    """Whether the working tree still matches a commit, asked of git once per commit."""

    root: Path
    run: Runner
    top: Path | None = None
    seen: dict[str, bool] = dataclasses.field(default_factory=dict)

    def is_stale(self, head: str | None) -> bool:
        """Return True when a file outside `.plan/` differs between `head` and the working tree.

        Args:
            head: The commit the sign-off was given at, or None when it names none.

        Returns:
            True when the work changed since `head`; False for no `head` or outside a repository.
        """
        if head is None:
            return False
        if head not in self.seen:
            top = self.top or repository(self.root, self.run)
            if top is None:
                return False
            self.top = top
            self.seen[head] = bool(changed_since(top, head, self.root, self.run))
        return self.seen[head]


def role_states(task: Task, roles: Sequence[str], stale: StaleCheck) -> list[RoleState]:
    """Return the state of each required role's sign-off on `task`.

    Args:
        task: The task to check.
        roles: The roles that must have signed off.
        stale: The check of whether the work changed since a commit.

    Returns:
        One state per role: `missing`, `failed`, `stale` or `ok`.
    """
    latest = latest_by_role(task)
    states: list[RoleState] = []
    for role in roles:
        found = latest.get(role)
        if found is None:
            state = "missing"
        elif not found.passed:
            state = "failed"
        elif stale.is_stale(found.head):
            state = "stale"
        else:
            state = "ok"
        states.append(RoleState(role=role, state=state))
    return states


def unmet_roles(
    task: Task, implied: Sequence[str], rules: Sequence[SignoffRule], stale: StaleCheck
) -> list[RoleState]:
    """Return the required roles of `task`, with the `implied` tags it is about to gain, not `ok`.

    Args:
        task: The task to check.
        implied: The tags the task is about to gain.
        rules: The sign-off rules; none, or a task they do not apply to, gives no roles.
        stale: The check of whether the work changed since a commit.

    Returns:
        The states of the roles that are not `ok`.
    """
    if not rules or not applies_to(task):
        return []
    roles = required_roles([*task.tags, *implied], rules)
    return [state for state in role_states(task, roles, stale) if state.state != "ok"]


def missing_signoffs(task: Task, states: Sequence[RoleState]) -> TpError:
    """Return the `E_SIGNOFF_MISSING` error listing each role that is not `ok`.

    Args:
        task: The task that lacks sign-offs.
        states: The state of each required role.

    Returns:
        The error, with the unmet roles in its details.
    """
    unmet = [state for state in states if state.state != "ok"]
    summary = ", ".join(f"{state.role} {state.state}" for state in unmet)
    return TpError(
        ErrorCode.E_SIGNOFF_MISSING,
        f"{task.id} lacks the sign-offs its tags need: {summary}",
        details={"id": task.id, "roles": [dataclasses.asdict(state) for state in unmet]},
        hint=(
            "have a verifier other than the builder run "
            f"`tp task attest {task.id} --role ROLE --result pass` on the current work"
        ),
    )


def builder_of(task_id: str, events: Sequence[Event]) -> str | None:
    """Return the actor of the latest `start` event of `task_id`, or None if it was never started.

    Args:
        task_id: The id of the task.
        events: The events to search, oldest first.

    Returns:
        The builder's actor name, or None when there is no `start` event.
    """
    builder: str | None = None
    for event in events:
        if event.target == task_id and event.action == "start":
            builder = event.actor
    return builder


@dataclasses.dataclass(frozen=True)
class AttestRequest:
    """What `tp task attest` was asked to record."""

    task_id: str
    role: str
    result: Literal["pass", "fail"]
    note: str | None = None
    head: str | None = None


def _check_attest(task: Task, request: AttestRequest, actor: str, builder: str | None) -> None:
    """Raise unless `task` is doing and `actor` is not the one who started it.

    Raises:
        TpError: `E_TRANSITION` when the task is not doing, `E_SIGNOFF_ACTOR` when `actor`
            is the builder.
    """
    if task.status is not Status.doing:
        raise TpError(
            ErrorCode.E_TRANSITION,
            f"{task.id} is {task.status}; a sign-off is recorded only on a doing task",
            details={"id": task.id, "status": str(task.status)},
            hint="sign off while the task is doing, before `tp task done`",
        )
    if builder is not None and actor == builder:
        raise TpError(
            ErrorCode.E_SIGNOFF_ACTOR,
            f"{actor} started {task.id}, so it cannot sign it off as {request.role}",
            details={"id": task.id, "actor": actor, "role": request.role},
            hint="a different agent signs off; set TP_ACTOR to name it",
        )


def attest(
    tx: Transaction,
    request: AttestRequest,
    builder: str | None,
    now: Callable[[], datetime],
) -> Task:
    """Record a sign-off on a doing task, by an actor other than its builder.

    Args:
        tx: The open transaction holding the tasks.
        request: The sign-off to record.
        builder: The actor who started the task, or None when unknown.
        now: The clock that stamps the sign-off.

    Returns:
        The task, with the sign-off added.
    """
    task = tx.get(request.task_id)
    _check_attest(task, request, tx.actor, builder)
    stamp = now()
    note = (request.note or "").strip() or None
    attestation = Attestation(
        ts=stamp,
        actor=tx.actor,
        role=request.role.strip(),
        result=request.result,
        note=note,
        head=request.head,
    )
    updated = task.updated({
        "attestations": [*task.attestations, attestation],
        "updated_at": stamp,
    })
    tx.replace(updated, "attest")
    return updated
