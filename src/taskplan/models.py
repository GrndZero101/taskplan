"""The stored records: Task, Doc frontmatter and Event, with their enums and id helpers.

Every model keeps unknown fields (`extra="allow"`), so a file written by a newer version of `tp`
round-trips through an older one without losing data. Status transition rules live in
`transitions.py`; these models only check that a single record is self-consistent.

Fields added after 0.1.0 (`SPARSE_FIELDS`, `SPARSE_RESULT_FIELDS`) are left out of the serialized
form while they hold their empty default, so a store that does not use them is written exactly as
0.1.0 wrote it.
"""

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

ID_PATTERN = re.compile(r"^(?P<prefix>[A-Z][A-Z0-9]*)-(?P<number>\d+)$")
# A task in another registered project, such as `api:T-0012` (0.4.0).
QUALIFIED_ID_PATTERN = re.compile(r"^(?P<project>[a-z][a-z0-9-]*):(?P<id>[A-Z][A-Z0-9]*-\d+)$")
ID_WIDTH = 4
# An id as a person may type it: any case, with or without leading zeros, e.g. `m-1`.
SHORT_ID_PATTERN = re.compile(r"^(?P<prefix>[A-Za-z][A-Za-z0-9]*)-(?P<number>\d+)$")


class Kind(StrEnum):
    """What a task is."""

    milestone = "milestone"
    task = "task"
    bug = "bug"
    chore = "chore"
    checkpoint = "checkpoint"


class Status(StrEnum):
    """Where a task is in its life."""

    todo = "todo"
    doing = "doing"
    blocked = "blocked"
    done = "done"
    cancelled = "cancelled"


class Owner(StrEnum):
    """Who has to do a task: the agent (the default) or the human owner."""

    agent = "agent"
    human = "human"


CLOSED = frozenset({Status.done, Status.cancelled})
# Task fields added after 0.1.0, omitted from the serialized task while None or empty.
SPARSE_FIELDS = (
    "approval",
    "branch",
    "refs",
    "allow_paths",
    "attestations",
    "rounds",
    "questions",
    "needs_decision",
    "waits_on",
    "replaced_by",
    "owner",
    "focus",
    "parked",
    "status_since",
)
SPARSE_RESULT_FIELDS = ("output_file", "output_dropped")
SPARSE_PARKED_FIELDS = ("reason", "from_parent")
# A question's decision fields (0.9.0), left out of a free-text question as written before them.
SPARSE_DECISION_FIELDS = ("context", "options", "recommended", "mode", "delegated", "resolution")
SPARSE_OPTION_FIELDS = ("cost",)
SPARSE_RESOLUTION_FIELDS = ("choice", "note")
# A decision's option keys, in order: three at most, so a multiple-choice prompt of four always
# has room for "let the agent decide".
OPTION_KEYS = ("a", "b", "c")
MIN_OPTIONS = 2
# The kinds of task that can be parked: work, never a milestone or a person's checkpoint.
PARKABLE = frozenset({Kind.task, Kind.bug, Kind.chore})
EMPTY_DEFAULTS: tuple[object, ...] = (None, [], {}, "", False)


def drop_empty(data: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    """Remove each key of `names` from `data` whose value is an empty default.

    Args:
        data: The dict to trim, changed in place.
        names: The keys that may be dropped when empty.

    Returns:
        `data`, for use as a serializer's result.
    """
    for name in names:
        if name in data and any(data[name] == empty for empty in EMPTY_DEFAULTS):
            del data[name]
    return data


class DocKind(StrEnum):
    """What a document is."""

    spec = "spec"
    plan = "plan"
    adr = "adr"
    note = "note"


class DocStatus(StrEnum):
    """Where a document is in its life."""

    draft = "draft"
    approved = "approved"
    superseded = "superseded"


def utc_now() -> datetime:
    """Return the current UTC time, to the second. The default clock for every mutation.

    Returns:
        The time now, timezone-aware, without microseconds.
    """
    return datetime.now(UTC).replace(microsecond=0)


def format_id(prefix: str, number: int) -> str:
    """Return an id such as `T-0001` from its prefix and number.

    Args:
        prefix: The id prefix, such as `T`.
        number: The number, zero-padded to the id width.

    Returns:
        The formatted id.
    """
    return f"{prefix}-{number:0{ID_WIDTH}d}"


def canonical_id(raw: str) -> str:
    """Return the full id a short one names: `m-1` is `M-0001`; anything else is returned as is.

    Every id tp makes goes through `format_id`, so expanding the text names the same record a
    lookup by prefix and number would.

    Args:
        raw: An id as given, in any case, with or without leading zeros.

    Returns:
        The id as `format_id` writes it, or `raw` when it is not an id.
    """
    match = SHORT_ID_PATTERN.match(raw)
    if match is None:
        return raw
    return format_id(match["prefix"].upper(), int(match["number"]))


def id_sort_key(item_id: str) -> tuple[str, int]:
    """Sort ids by prefix, then numerically, so `T-10000` follows `T-9999`.

    Args:
        item_id: The id to key.

    Returns:
        The prefix and number to sort by; the whole id and 0 when it does not parse.
    """
    match = ID_PATTERN.match(item_id)
    if match is None:
        return (item_id, 0)
    return (match["prefix"], int(match["number"]))


def id_number(item_id: str, prefix: str) -> int | None:
    """Return the number in `item_id` when it carries `prefix`, else None.

    Args:
        item_id: The id to read.
        prefix: The prefix it must carry.

    Returns:
        The id's number, or `None` when it does not parse or has another prefix.
    """
    match = ID_PATTERN.match(item_id)
    if match is None or match["prefix"] != prefix:
        return None
    return int(match["number"])


def normalize_glob(glob: str) -> str:
    """Return `glob` with `/` separators and no leading `./`.

    Args:
        glob: The glob to clean.

    Returns:
        The cleaned glob.
    """
    clean = glob.strip().replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    return clean


def normalize_ref(raw: str) -> str:
    """Return `raw` with `/` separators, no leading `./` and no empty anchor; reject no path.

    Args:
        raw: The ref, `path` or `path#anchor`.

    Returns:
        The cleaned ref.

    Raises:
        ValueError: When the ref has no path.
    """
    path, _, anchor = raw.strip().partition("#")
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    if not path:
        msg = f"ref {raw!r} has no path; give one relative to the repo root, e.g. docs/a.md#b"
        raise ValueError(msg)
    return f"{path}#{anchor}" if anchor else path


class Note(BaseModel):
    """A timestamped progress note on a task."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    text: str


class VerifyResult(BaseModel):
    """The outcome of the last verify run on a task."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    exit_code: int
    duration_s: float
    output_tail: str
    timed_out: bool = False
    # Set when `verify_output` keeps the tail out of the store: in this local file, or nowhere.
    output_file: str | None = None
    output_dropped: bool = False

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out each field of `SPARSE_RESULT_FIELDS` at its default.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_RESULT_FIELDS)

    @property
    def passed(self) -> bool:
        """Return True when the command exited 0 within its timeout."""
        return self.exit_code == 0 and not self.timed_out


class Approval(BaseModel):
    """Who closed a checkpoint with `tp task approve`, and when."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    actor: str
    git_user: str | None = None
    note: str | None = None


class Attestation(BaseModel):
    """A verifier's sign-off on a task: its role, pass or fail, and the commit it saw."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    actor: str
    role: str = Field(min_length=1)
    result: Literal["pass", "fail"]
    note: str | None = None
    head: str | None = None

    @property
    def passed(self) -> bool:
        """Return True for a passing sign-off."""
        return self.result == "pass"


class DecisionMode(StrEnum):
    """Whether the work waits for a decision: `provisional` goes ahead on the recommendation."""

    provisional = "provisional"
    blocking = "blocking"


class Via(StrEnum):
    """How a decision was settled: by the owner, as recommended, by the agent, or a custom answer."""

    owner = "owner"
    recommended = "recommended"
    agent = "agent"
    custom = "custom"


class Option(BaseModel):
    """One choice of a decision: its key (`a` to `c`), a label, and what choosing it costs."""

    model_config = ConfigDict(extra="allow")

    key: str = Field(pattern=r"^[a-c]$")
    label: str = Field(min_length=1)
    cost: str | None = None

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out a cost that is not set.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_OPTION_FIELDS)


class Delegated(BaseModel):
    """When, and by whom, a decision was handed to the agent to settle."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    by: str


class Resolution(BaseModel):
    """How a decision was settled: the option chosen (None for a custom answer), and why."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    by: str
    via: Via
    choice: str | None = None
    note: str | None = None

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out a choice or a note that is not set.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_RESOLUTION_FIELDS)


class Question(BaseModel):
    """A question an agent recorded instead of asking, and the owner's answer once given.

    With options it is a decision (0.9.0, docs/spec-decisions.md): context, two or three options,
    a recommendation, a mode, and once handed over or settled, `delegated` and `resolution`.
    Settling one also fills `answer`, so a reader of plain questions sees it answered.
    """

    model_config = ConfigDict(extra="allow")

    n: int = Field(ge=1)
    ts: datetime
    actor: str
    text: str = Field(min_length=1)
    answer: str | None = None
    answered_at: datetime | None = None
    answered_by: str | None = None
    context: str | None = None
    options: list[Option] = Field(default_factory=list)
    recommended: str | None = None
    mode: DecisionMode | None = None
    delegated: Delegated | None = None
    resolution: Resolution | None = None

    @model_validator(mode="after")
    def _check_decision(self) -> Self:
        """Check a decision's options, recommendation, mode and resolution agree.

        Returns:
            The question, unchanged.

        Raises:
            ValueError: When a free-text question carries decision fields, or a decision's
                options, recommendation, mode or resolution are inconsistent.
        """
        if not self.options:
            if any((self.recommended, self.mode, self.delegated, self.resolution)):
                msg = "a question without options cannot carry a recommendation, mode or resolution"
                raise ValueError(msg)
            return self
        _check_options(self.options)
        keys = [option.key for option in self.options]
        if self.mode is None:
            msg = "a decision needs a mode: provisional or blocking"
            raise ValueError(msg)
        if self.recommended is not None and self.recommended not in keys:
            msg = f"recommended {self.recommended} is not one of the options {', '.join(keys)}"
            raise ValueError(msg)
        if self.mode is DecisionMode.provisional and self.recommended is None:
            msg = "a provisional decision needs a recommendation, which it acts on"
            raise ValueError(msg)
        if self.resolution is not None:
            _check_resolution(self.resolution, keys)
        return self

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out the decision fields of a free-text question.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_DECISION_FIELDS)


def _check_options(options: list[Option]) -> None:
    """Raise unless there are two or three options, keyed `a`, `b`, `c` in order.

    Raises:
        ValueError: When the count or the keys are wrong.
    """
    if not MIN_OPTIONS <= len(options) <= len(OPTION_KEYS):
        msg = f"a decision has {MIN_OPTIONS} to {len(OPTION_KEYS)} options, not {len(options)}"
        raise ValueError(msg)
    keys = tuple(option.key for option in options)
    if keys != OPTION_KEYS[: len(options)]:
        msg = f"option keys must run {', '.join(OPTION_KEYS[: len(options)])} in order"
        raise ValueError(msg)


def _check_resolution(resolution: Resolution, keys: list[str]) -> None:
    """Raise unless a resolution names one of `keys`, or none for a custom answer.

    Raises:
        ValueError: When the choice does not match how it was settled.
    """
    if resolution.via is Via.custom:
        if resolution.choice is not None:
            msg = "a custom answer names no option"
            raise ValueError(msg)
        return
    if resolution.choice not in keys:
        msg = f"resolution choice {resolution.choice} is not one of the options {', '.join(keys)}"
        raise ValueError(msg)


class Parked(BaseModel):
    """Why and when a task was parked, and the milestone it came from (0.8.0)."""

    model_config = ConfigDict(extra="allow")

    ts: datetime
    reason: str | None = None
    from_parent: str | None = None

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out a reason or an origin that is not set.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_PARKED_FIELDS)


class Task(BaseModel):
    """One unit of work. Field order here is the key order in `tasks.jsonl`."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(pattern=ID_PATTERN.pattern)
    title: str = Field(min_length=1)
    kind: Kind = Kind.task
    status: Status = Status.todo
    parent: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    priority: int = Field(default=2, ge=0, le=3)
    description: str = ""
    acceptance: list[str] = Field(default_factory=list)
    verify: str | None = None
    docs: list[str] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    notes: list[Note] = Field(default_factory=list)
    blocked_reason: str | None = None
    commit: str | None = None
    branch: str | None = None
    last_verify: VerifyResult | None = None
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    done_at: datetime | None = None
    # When the task entered its status; set by `updated` on every change of status (0.11.0).
    status_since: datetime | None = None
    approval: Approval | None = None
    # Globs of protected paths this task may change; added only by a person (0.3.0).
    allow_paths: list[str] = Field(default_factory=list)
    # Verifiers' sign-offs, oldest first; the latest per role counts (0.3.0).
    attestations: list[Attestation] = Field(default_factory=list)
    # Times `tp task done` was refused by a failing verify or a failed sign-off (0.3.0).
    rounds: int = Field(default=0, ge=0)
    # Questions recorded with `tp question ask`, numbered from 1; and whether a decision blocks it (0.3.0).
    questions: list[Question] = Field(default_factory=list)
    needs_decision: bool = False
    # Tasks in other registered projects that must be done on their main_ref first (0.4.0).
    waits_on: list[str] = Field(default_factory=list)
    # The tasks a cancelled task's work moved to (`tp task cancel --replaced-by`, 0.5.0).
    replaced_by: list[str] = Field(default_factory=list)
    # Who has to do it; only `human` is stored, `agent` is the default (0.5.0).
    owner: Owner | None = None
    # A milestone the owner is driving to completion (0.5.0); `tp task next` offers its work first.
    focus: bool = False
    # Set while the task is parked: off the critical path, under the Parked milestone (0.8.0).
    parked: Parked | None = None

    @model_serializer(mode="wrap")
    def _drop_unused_sparse_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out each field of `SPARSE_FIELDS` that is None or empty.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), SPARSE_FIELDS)

    @field_validator("owner")
    @classmethod
    def _store_only_human(cls, owner: Owner | None) -> Owner | None:
        """Return no owner for `agent`, the default, so it is never written; else `owner`.

        Args:
            owner: The owner as given.

        Returns:
            `None` for `agent`, otherwise `owner`.
        """
        return None if owner is Owner.agent else owner

    @field_validator("waits_on")
    @classmethod
    def _check_waits(cls, waits: list[str]) -> list[str]:
        """Return `waits` once each entry is a qualified id such as `api:T-0012`.

        Args:
            waits: The `waits_on` entries.

        Returns:
            `waits`, unchanged.

        Raises:
            ValueError: When an entry does not name a project and an id.
        """
        for entry in waits:
            if QUALIFIED_ID_PATTERN.fullmatch(entry) is None:
                msg = f"waits_on entry {entry!r} must name a project and an id, e.g. api:T-0012"
                raise ValueError(msg)
        return waits

    @field_validator("allow_paths")
    @classmethod
    def _normalize_globs(cls, globs: list[str]) -> list[str]:
        """Return each glob with `/` separators, once.

        Args:
            globs: The allowed path globs.

        Returns:
            The cleaned globs, without repeats.

        Raises:
            ValueError: When a glob is empty.
        """
        normalized: list[str] = []
        for glob in globs:
            clean = normalize_glob(glob)
            if not clean:
                msg = "an allowed path needs a glob, e.g. tests/golden/**"
                raise ValueError(msg)
            if clean not in normalized:
                normalized.append(clean)
        return normalized

    @field_validator("refs")
    @classmethod
    def _normalize_refs(cls, refs: list[str]) -> list[str]:
        """Return each ref with `/` separators, whatever the platform, and each one once.

        Args:
            refs: The task's refs.

        Returns:
            The cleaned refs, without repeats.
        """
        normalized: list[str] = []
        for ref in refs:
            clean = normalize_ref(ref)
            if clean not in normalized:
                normalized.append(clean)
        return normalized

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Return the task once it is consistent; reject what could not be right.

        Rejected: a title spanning lines, a blocked task with no reason, a self-dependency, a
        focused task that is not a milestone, and a parked task that is not a todo task, bug or
        chore.

        Returns:
            The task itself.

        Raises:
            ValueError: When the task is inconsistent in one of those ways.
        """
        if "\n" in self.title:
            msg = f"task {self.id}: title must be one line; put detail in the description"
            raise ValueError(msg)
        if self.status is Status.blocked and not self.blocked_reason:
            msg = f"task {self.id}: a blocked task needs blocked_reason; pass --reason"
            raise ValueError(msg)
        if self.id in self.depends_on:
            msg = f"task {self.id} cannot depend on itself"
            raise ValueError(msg)
        if self.focus and self.kind is not Kind.milestone:
            msg = f"task {self.id}: only a milestone can be focused"
            raise ValueError(msg)
        self._check_parked()
        return self

    def _check_parked(self) -> None:
        """Raise unless a parked task is a todo task, bug or chore.

        Raises:
            ValueError: When a parked task is of another kind or status.
        """
        if self.parked is None:
            return
        if self.kind not in PARKABLE:
            msg = f"task {self.id}: a {self.kind} cannot be parked; only a task, bug or chore"
            raise ValueError(msg)
        if self.status is not Status.todo:
            msg = f"task {self.id}: a parked task is todo, not {self.status}; unpark it first"
            raise ValueError(msg)

    def updated(self, changes: dict[str, Any]) -> Task:
        """Return a validated copy with `changes` applied; unknown fields are kept.

        Args:
            changes: The fields to set, by name.

        Returns:
            The new, validated task, its `status_since` set to the change's `updated_at` (else
            now) when the change moves it to another status.
        """
        data = self.model_dump()
        data.update(changes)
        if "status" in changes and Status(changes["status"]) is not self.status:
            data["status_since"] = changes.get("updated_at") or utc_now()
        return Task.model_validate(data)


class Doc(BaseModel):
    """A plan, spec, ADR or note: the YAML frontmatter of a file in `.plan/docs/`."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(pattern=ID_PATTERN.pattern)
    title: str = Field(min_length=1)
    kind: DocKind = DocKind.note
    status: DocStatus = DocStatus.draft
    tasks: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    # When the doc entered its status, set by `tp doc status` (0.11.0); None in an older doc.
    status_since: datetime | None = None


class Event(BaseModel):
    """One line of the append-only audit log, `events.jsonl`.

    `run` names the run open when the event was written (0.3.0); it is left out when there is none.
    `origin` names the store a foreign write came from (0.4.0), and is left out on any other write.
    """

    model_config = ConfigDict(extra="allow")

    ts: datetime
    actor: str
    action: str
    target: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    run: str | None = None
    origin: str | None = None

    @model_serializer(mode="wrap")
    def _drop_unused_run(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialize, leaving out an unset `run` and `origin`, so older stores keep their shape.

        Args:
            handler: Pydantic's default serializer.

        Returns:
            The serialized fields.
        """
        return drop_empty(handler(self), ("run", "origin"))


class Run(BaseModel):
    """One unattended run, from `tp run start` to `tp run end`: a line of `runs.jsonl`."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(pattern=ID_PATTERN.pattern)
    label: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    actor: str
    end_reason: str | None = None
