"""`tp task attest`: record a verifier's sign-off on a doing task.

The sign-off records the role, pass or fail, an optional note, the actor (`TP_ACTOR`) and HEAD's
commit, so `tp task done` can tell when the work changed after the review. The actor who started the
task cannot sign it off (`signoffs.attest`).
"""

from typing import Annotated, Literal

import typer

from ..gitinfo import head_or_none
from ..options import runtime
from ..signoffs import AttestRequest, attest, builder_of
from .args import TaskIdArg, moved, task_data, task_result

RoleOption = Annotated[
    str, typer.Option("--role", help="The verifier's role, e.g. review.", show_default=False)
]
ResultOption = Annotated[
    Literal["pass", "fail"],
    typer.Option("--result", help="pass or fail.", show_default=False),
]
NoteOption = Annotated[str | None, typer.Option("--note", help="Why; recorded with the sign-off.")]


def attest_command(
    ctx: typer.Context,
    task_id: TaskIdArg,
    *,
    role: RoleOption,
    result: ResultOption,
    note: NoteOption = None,
) -> None:
    """Sign off a doing task in a role, as pass or fail; not by the actor who started it."""
    rt = runtime(ctx)
    store = rt.store()
    store.ensure_writable()
    builder = builder_of(task_id, store.load_events())
    request = AttestRequest(
        task_id=task_id, role=role, result=result, note=note, head=head_or_none(store.paths.root)
    )
    with store.transaction(rt.settings.actor) as tx:
        task = attest(tx, request, builder, tx.now)
    data = task_result(task, task_data(task), full=rt.settings.full)
    rt.emitter.ok(data, moved(task, f"{role} {result}"), brief=task.id)
