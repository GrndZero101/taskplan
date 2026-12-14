"""`tp plan park` and `tp plan unpark`: set work aside off the critical path, and bring it back."""

from typing import Annotated, Any

import typer
from rich.text import Text

from ..docs import DocStore
from ..options import Runtime, expand_id, runtime
from ..parking import Holding, Moved, ParkRequest, UnparkRequest, park, unpark
from .args import ReasonOption, TaskIdArg, moved, task_data, task_result

WithDependentsOption = Annotated[
    bool,
    typer.Option(
        "--with-dependents", help="Park every open task that depends on it too, transitively."
    ),
]
WithDependenciesOption = Annotated[
    bool,
    typer.Option(
        "--with-dependencies",
        help="Unpark every parked task it depends on too, transitively.",
    ),
]
UnparkParentOption = Annotated[
    str | None,
    typer.Option(
        "--parent",
        help="Milestone to put it under, instead of the one it came from.",
        callback=expand_id,
    ),
]
UnparkInboxOption = Annotated[
    bool, typer.Option("--inbox", help="Put it under the Inbox, creating it if needed.")
]


def _holding(rt: Runtime) -> Holding:
    """Return the project's milestone prefix, docs and `require_parent`, as parking needs them."""
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    return Holding(rt.prefixes().milestone, docs, rt.settings.require_parent)


def _text(outcome: Moved, verb: str, others_label: str) -> Text:
    """Return the confirmation, with the others that moved along on a second line."""
    text = moved(outcome.task, verb)
    if outcome.others:
        text.append(f"\n{others_label}: {', '.join(outcome.others)}")
    return text


def _result(rt: Runtime, outcome: Moved, others_key: str) -> dict[str, Any]:
    """Return the task's ack and the others that moved with it, or with --full the whole task."""
    others = {others_key: outcome.others}
    whole = task_data(outcome.task) | others
    return task_result(outcome.task, whole, full=rt.settings.full, **others)


def park_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    reason: ReasonOption = None,
    with_dependents: WithDependentsOption = False,
) -> None:
    """Park a task: off the critical path, never handed out or counted; --reason is required."""
    rt = runtime(ctx)
    request = ParkRequest(task_id, reason, with_dependents=with_dependents)
    holding = _holding(rt)
    with rt.store().transaction(rt.settings.actor) as tx:
        outcome = park(tx, request, holding)
    data = _result(rt, outcome, "parked_dependents")
    rt.emitter.ok(data, _text(outcome, "parked", "parked with it"), brief=outcome.task.id)


def unpark_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    parent: UnparkParentOption = None,
    inbox: UnparkInboxOption = False,
    with_dependencies: WithDependenciesOption = False,
) -> None:
    """Bring a parked task back, under the milestone it came from unless --parent or --inbox."""
    rt = runtime(ctx)
    request = UnparkRequest(task_id, parent, inbox=inbox, with_dependencies=with_dependencies)
    holding = _holding(rt)
    with rt.store().transaction(rt.settings.actor) as tx:
        outcome = unpark(tx, request, holding)
    data = _result(rt, outcome, "unparked_dependencies")
    rt.emitter.ok(data, _text(outcome, "unparked", "unparked with it"), brief=outcome.task.id)
