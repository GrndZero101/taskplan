"""The human actions, one typed request and one function each, shared by the CLI and the TUI.

The flow: a caller builds a request (`Approve`, `Answer`, ...) naming the task by its bare id and
the project it lives in, if any. `request.argv()` renders the `tp` command that does the same
thing, with the subject qualified so it works from any directory; the TUI shows it, and the parity
test parses it with the real CLI. The matching function (`approve`, `answer`, ...) takes the
`Runtime` for that project (`options.runtime_from_options`) and the request, calls the domain
function underneath (`gate.complete`, `lifecycle`, `questions`, `focusing`, `editing`) and returns
what changed. `run` dispatches any request but `Open` to its function, for the TUI.

The CLI commands build the same requests, so the TUI can never do what the CLI cannot.
"""

import dataclasses
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from . import lifecycle, settling
from .config import Settings
from .decide_many import Target as DecideTarget
from .decide_many import settle_targets
from .docs import DocStore
from .editing import TaskEdit, apply_edit
from .errors import ErrorCode, TpError, task_not_found
from .focusing import focus as focus_milestones
from .focusing import unfocus as unfocus_milestones
from .gate import DoneRequest, GatePolicy, GateTools, complete
from .gitinfo import git_user_name
from .launching import Launch, Target, has_display, plan_launch, task_links
from .models import Task
from .options import Runtime
from .preconditions import Unmet, approve_refusal, done_refusal, raise_refusal
from .registry import load_registry, registry_path
from .rework import Workshop
from .sensitive import CheckpointPolicy
from .settling import Settled
from .terminal import at_terminal, needs_terminal
from .verify_output import OutputMode
from .waits import WaitReader, unsatisfied


def qualified(project: str | None, task_id: str) -> str:
    """Return `task_id` prefixed with its project, when there is one.

    Args:
        project: The project name, or `None` for the current one.
        task_id: The bare task id.

    Returns:
        `project:task_id`, or `task_id` alone without a project.
    """
    return f"{project}:{task_id}" if project else task_id


@dataclasses.dataclass(frozen=True)
class Approve:
    """Approve a checkpoint: `tp task approve ID [--note N]`."""

    project: str | None
    task: str
    note: str | None = None

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        tail = ["--note", self.note] if self.note else []
        return ["task", "approve", qualified(self.project, self.task), *tail]


@dataclasses.dataclass(frozen=True)
class Done:
    """Finish a task: `tp task done ID [--force-start]`; `force_start` closes a todo task directly."""

    project: str | None
    task: str
    force_start: bool = False

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        tail = ["--force-start"] if self.force_start else []
        return ["task", "done", qualified(self.project, self.task), *tail]


@dataclasses.dataclass(frozen=True)
class Answer:
    """Answer question `number` of a task: `tp question answer ID N TEXT`."""

    project: str | None
    task: str
    number: int
    text: str

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return [
            "question",
            "answer",
            qualified(self.project, self.task),
            str(self.number),
            self.text,
        ]


@dataclasses.dataclass(frozen=True)
class Decide:
    """Settle decision `number` of a task, or hand it to the agent: `tp question decide ID N ...`."""

    project: str | None
    task: str
    number: int
    choice: str | None = None
    recommended: bool = False
    agent: bool = False
    note: str | None = None

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        args = ["question", "decide", qualified(self.project, self.task), str(self.number)]
        if self.choice is not None:
            args.append(self.choice)
        if self.recommended:
            args.append("--recommended")
        if self.agent:
            args.append("--agent")
        if self.note:
            args.extend(["--note", self.note])
        return args


@dataclasses.dataclass(frozen=True)
class Focus:
    """Focus milestones: `tp plan focus ID...`."""

    project: str | None
    ids: tuple[str, ...]

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return ["plan", "focus", *(qualified(self.project, one) for one in self.ids)]


@dataclasses.dataclass(frozen=True)
class Unfocus:
    """Clear focus on milestones: `tp plan unfocus ID...`."""

    project: str | None
    ids: tuple[str, ...]

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return ["plan", "unfocus", *(qualified(self.project, one) for one in self.ids)]


@dataclasses.dataclass(frozen=True)
class SetPriority:
    """Set a task's priority: `tp task edit ID --priority N`."""

    project: str | None
    task: str
    priority: int

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return [
            "task",
            "edit",
            qualified(self.project, self.task),
            "--priority",
            str(self.priority),
        ]


@dataclasses.dataclass(frozen=True)
class Unblock:
    """Move a blocked task back to todo: `tp task unblock ID`."""

    project: str | None
    task: str

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return ["task", "unblock", qualified(self.project, self.task)]


@dataclasses.dataclass(frozen=True)
class AddNote:
    """Append a note to a task: `tp task note ID TEXT`."""

    project: str | None
    task: str
    text: str

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        return ["task", "note", qualified(self.project, self.task), self.text]


@dataclasses.dataclass(frozen=True)
class FixDependency:
    """Drop a cancelled dependency, adding its replacements: `tp task edit ID --rm-dep X --add-dep Y`.

    Dependency ids stay bare: they name tasks in the subject's own store.
    """

    project: str | None
    task: str
    remove: str
    add: tuple[str, ...] = ()

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        argv = ["task", "edit", qualified(self.project, self.task), "--rm-dep", self.remove]
        for other in self.add:
            argv += ["--add-dep", other]
        return argv


@dataclasses.dataclass(frozen=True)
class Open:
    """Launch on a task: `tp task open ID --terminal|--browser|--claude [--link N] [--dir PATH]`.

    Not run by `run`: the TUI starts it itself, so it can suspend for an inline launch.
    `directory`, when set, is where a terminal or claude starts instead of the project root.
    """

    project: str | None
    task: str
    target: Target
    link: int = 1
    directory: Path | None = None

    def argv(self) -> list[str]:
        """Return the equivalent `tp` arguments.

        Returns:
            The arguments after `tp`, with the task qualified by its project.
        """
        tail = ["--link", str(self.link)] if self.link != 1 else []
        if self.directory is not None:
            tail += ["--dir", str(self.directory)]
        return ["task", "open", qualified(self.project, self.task), f"--{self.target.value}", *tail]


Request = (
    Approve
    | Done
    | Answer
    | Decide
    | Focus
    | Unfocus
    | SetPriority
    | Unblock
    | AddNote
    | FixDependency
)


def gate_policy(settings: Settings, timeout: float | None = None) -> GatePolicy:
    """Return the verify rules from settings, with a one-run timeout override.

    Args:
        settings: The loaded settings.
        timeout: Seconds for this run only; `None` uses `verify_timeout`.

    Returns:
        The policy the done gate applies.
    """
    return GatePolicy(
        require_verify=settings.require_verify,
        allow_skip_verify=settings.allow_skip_verify,
        timeout=timeout if timeout is not None else settings.verify_timeout,
        shell=settings.verify_shell,
        output=OutputMode(settings.verify_output),
        path_rules=tuple(settings.path_rules),
        main_ref=settings.main_ref,
        signoff_rules=tuple(settings.signoff_rules),
        max_rounds=settings.max_rounds,
        checkpoints=CheckpointPolicy(
            tags=tuple(settings.checkpoint_after_tags),
            auto=settings.auto_checkpoint,
            prefix=settings.checkpoint_prefix,
        ),
    )


def _refuse_early(
    loaded: list[Task],
    task_id: str,
    reader: WaitReader,
    refusal: Callable[[Task, Mapping[str, Task], Unmet, WaitReader | None], TpError | None],
) -> None:
    """Raise what `refusal` finds against task `task_id`; an unknown id passes to the gate."""
    tasks = {one.id: one for one in loaded}
    found = tasks.get(task_id)
    if found is None:
        return
    raise_refusal(refusal(found, tasks, unsatisfied([found], reader), reader))


def approve(
    rt: Runtime,
    request: Approve,
    *,
    terminal: Callable[..., bool] = at_terminal,
    tools: GateTools | None = None,
    timeout: float | None = None,
) -> Task:
    """Close a checkpoint as a person, after its verify command; refuse without a terminal.

    Args:
        rt: The runtime of the project the task lives in.
        request: The approval, naming the task and an optional note.
        terminal: Says whether a person is at a terminal; replaced in tests.
        tools: The gate's collaborators; defaults to a fresh wait reader.
        timeout: Seconds for the verify command, for this run only.

    Returns:
        The task after it is closed.

    Raises:
        TpError: `E_USAGE` when approval needs a terminal and there is none.
    """  # noqa: DOC501, DOC502 - ruff reads `raise needs_terminal(...)` as a class; it raises TpError
    if not terminal(required=rt.settings.approve_requires_tty):
        action = "`tp task approve` of"
        raise needs_terminal(action, request.task)
    store = rt.store()
    reader = WaitReader()
    _refuse_early(store.load_tasks(), request.task, reader, approve_refusal)
    done_request = DoneRequest(
        task_id=request.task,
        approve=True,
        note=request.note,
        git_user=git_user_name(store.paths.root),
    )
    gate_tools = tools or GateTools(reader=reader)
    policy = gate_policy(rt.settings, timeout)
    return complete(store, rt.settings.actor, done_request, policy, gate_tools).task


def done(rt: Runtime, request: Done, *, tools: GateTools | None = None) -> Task:
    """Run a task's verify command and, if it passes, mark it done.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task to finish, and whether to close a todo task directly.
        tools: The gate's collaborators; defaults to a fresh wait reader.

    Returns:
        The task after the gate ran.
    """
    store = rt.store()
    reader = WaitReader()
    _refuse_early(store.load_tasks(), request.task, reader, done_refusal)
    gate_tools = tools or GateTools(reader=reader)
    done_request = DoneRequest(task_id=request.task, force_start=request.force_start)
    return complete(
        store, rt.settings.actor, done_request, gate_policy(rt.settings), gate_tools
    ).task


def _workshop(rt: Runtime) -> Workshop:
    """Return the project's id prefixes and docs, which a rework task is added with."""
    docs = DocStore(rt.store().paths.docs, rt.settings.doc_prefix)
    return Workshop(rt.prefixes(), docs)


def answer(rt: Runtime, request: Answer) -> Settled:
    """Record the owner's answer to one of a task's questions; a custom answer to a decision.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task, the question number and the answer text.

    Returns:
        The task and question after, and whether the task was unblocked.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return settling.answer(tx, request.task, request.number, request.text, _workshop(rt))


def decide(rt: Runtime, request: Decide) -> Settled:
    """Settle a decision with an option or its recommendation, or hand it to the agent.

    Args:
        rt: The runtime of the project the task lives in.
        request: The decision and how it is settled.

    Returns:
        The task and decision after, and whether the task was unblocked.
    """
    settle = settling.Settle(
        request.task,
        request.number,
        choice=request.choice,
        recommended=request.recommended,
        agent=request.agent,
        note=request.note,
    )
    with rt.store().transaction(rt.settings.actor) as tx:
        return settling.decide(tx, settle, _workshop(rt))


def decide_many(
    rt: Runtime, targets: Sequence[DecideTarget], how: settling.Settle
) -> list[Settled]:
    """Settle every decision `targets` name, in one transaction: all of them, or none.

    Args:
        rt: The runtime of the project every target lives in.
        targets: The targets, their ids without a project prefix.
        how: The key, `--recommended` or `--agent`, and the note.

    Returns:
        One outcome per decision settled, in order.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return settle_targets(tx, targets, how, _workshop(rt))


def focus(rt: Runtime, request: Focus) -> list[str]:
    """Focus milestones; return those that changed.

    Args:
        rt: The runtime of the project the milestones live in.
        request: The milestone ids to focus.

    Returns:
        The ids whose focus changed.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return focus_milestones(tx, request.ids)


def unfocus(rt: Runtime, request: Unfocus) -> list[str]:
    """Clear focus on milestones; return those that changed.

    Args:
        rt: The runtime of the project the milestones live in.
        request: The milestone ids to unfocus.

    Returns:
        The ids whose focus changed.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return unfocus_milestones(tx, request.ids)


def _edit(rt: Runtime, task_id: str, edit: TaskEdit) -> Task:
    """Return the task after applying one edit to it."""
    with rt.store().transaction(rt.settings.actor) as tx:
        return apply_edit(tx, task_id, edit)


def set_priority(rt: Runtime, request: SetPriority) -> Task:
    """Set a task's priority.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task and its new priority.

    Returns:
        The task after the edit.
    """
    return _edit(rt, request.task, TaskEdit(priority=request.priority))


def fix_dependency(rt: Runtime, request: FixDependency) -> Task:
    """Drop a cancelled dependency and add its replacements.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task, the dependency to drop and the ones to add.

    Returns:
        The task after the edit.
    """
    edit = TaskEdit(rm_deps=(request.remove,), add_deps=request.add)
    return _edit(rt, request.task, edit)


def unblock(rt: Runtime, request: Unblock) -> Task:
    """Move a blocked task back to todo.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task to unblock.

    Returns:
        The task after it is unblocked.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return lifecycle.unblock(tx, request.task)


def add_note(rt: Runtime, request: AddNote) -> Task:
    """Append a timestamped note to a task.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task and the note text.

    Returns:
        The task after the note is added.
    """
    with rt.store().transaction(rt.settings.actor) as tx:
        return lifecycle.add_note(tx, request.task, request.text)


def _run_focus(rt: Runtime, request: Focus | Unfocus) -> list[str]:
    """Return the milestone ids changed by running a focus or unfocus request."""
    if isinstance(request, Focus):
        return focus(rt, request)
    return unfocus(rt, request)


def _run_question(rt: Runtime, request: Answer | Decide) -> Task:
    """Return the task after answering or deciding one of its questions."""
    if isinstance(request, Answer):
        return answer(rt, request).task
    return decide(rt, request).task


def _run_task(rt: Runtime, request: Request) -> Task:  # noqa: PLR0911
    """Return the task changed by running `request` with its function.

    Raises:
        TypeError: When `request` is a type no action runs.
    """
    match request:
        case Approve():
            return approve(rt, request)
        case Done():
            return done(rt, request)
        case Answer() | Decide():
            return _run_question(rt, request)
        case SetPriority():
            return set_priority(rt, request)
        case Unblock():
            return unblock(rt, request)
        case AddNote():
            return add_note(rt, request)
        case FixDependency():
            return fix_dependency(rt, request)
    msg = f"no action runs {type(request).__name__}; add it to actions.run"
    raise TypeError(msg)


def run(rt: Runtime, request: Request) -> Task | list[str]:
    """Run any request with its function: the TUI's one entry point.

    Args:
        rt: The runtime of the project the request targets.
        request: Any request except `Open`.

    Returns:
        The changed task, or the changed milestone ids for a focus or unfocus.
    """
    if isinstance(request, Focus | Unfocus):
        return _run_focus(rt, request)
    return _run_task(rt, request)


def open_directory(rt: Runtime, request: Open) -> Path:
    """Return where `request`'s program starts: its directory, else the project root.

    Args:
        rt: The runtime of the project the task lives in.
        request: The launch asked for.

    Returns:
        The directory to start in.

    Raises:
        TpError: `E_USAGE` when the directory asked for is not an existing directory.
    """
    if request.directory is None:
        return rt.root()
    if not request.directory.is_dir():
        raise TpError(
            ErrorCode.E_USAGE,
            f"{request.directory} is not a directory here",
            details={"dir": str(request.directory)},
            hint="pass an existing directory to --dir, or leave it out for the project root",
        )
    return request.directory


def plan_open(rt: Runtime, request: Open, environ: Mapping[str, str] = os.environ) -> Launch:
    """Return the launch `request` asks for, from the task and this host's registry; run nothing.

    Args:
        rt: The runtime of the project the task lives in.
        request: The task, the launch target and the link number.
        environ: The environment, read for the display check.

    Returns:
        The planned launch.

    Raises:
        TpError: `E_NOT_FOUND` when no task has the id.
    """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it raises TpError
    found = [task for task in rt.store().load_tasks() if task.id == request.task]
    if not found:
        raise task_not_found(request.task)
    task = found[0]
    return plan_launch(
        request.target,
        root=open_directory(rt, request),
        qualified=qualified(request.project, request.task),
        bare=request.task,
        links=task_links(task.description or ""),
        link=request.link,
        launch=load_registry(registry_path()).launch,
        environ=environ,
        display=has_display(environ),
    )
