"""`tp store renumber ID`: give a task the next free id of its prefix, and make the store follow it.

The fix `tp merge-file` names when two branches each added a task under one id: run on the
incoming branch, commit, merge again. Under one transaction the task moves and the tasks naming it
are rewritten (`renumbering.renumber`), then its docs, local output file and own events follow
(`renumber_files.move_files`). A task in another registered project that waits on it names it as
`project:ID`, which this store cannot rewrite; when the store is registered the output says so
(`_waits_warning`), naming the entry to change there.
"""

from typing import Any

import typer
from rich.text import Text

from ..docs import DocStore
from ..models import drop_empty
from ..options import runtime
from ..renumber_files import MovedFiles, move_files
from ..renumbering import Renumbered, renumber
from ..verify_output import OutputMode, redactor
from .args import TaskIdArg


def _waits_warning(project: str | None, moved: Renumbered) -> str | None:
    """Return the warning about other projects' waits on the task, when this store has a name."""
    if project is None:
        return None
    return (
        f"another project's waits_on may name {project}:{moved.old}; it cannot be rewritten from "
        f"here: change it to {project}:{moved.new} in that project"
    )


def _summary(moved: Renumbered, files: MovedFiles, warning: str | None) -> Text:
    """Return the human lines: old and new id, then what else was rewritten."""
    text = Text.assemble((moved.old, "bold"), " -> ", (moved.new, "bold"), f": {moved.task.title}")
    if moved.rewritten:
        text.append(f"\nreferences rewritten in {', '.join(moved.rewritten)}")
    if files.docs:
        text.append(f"\ndocs relinked: {', '.join(files.docs)}")
    text.append(f"\n{files.events} event(s) of {moved.old} now name {moved.new}")
    if warning is not None:
        text.append(f"\nwarning: {warning}")
    return text


def renumber_command(ctx: typer.Context, task_id: TaskIdArg) -> None:
    """Give a task the next free id of its prefix; every reference in this store follows.

    For two branches that each added a task under one id: run it on the incoming branch,
    commit, and merge again. Rewritten: other tasks' parent, depends_on and replaced_by, a
    parked task's origin, the docs that link it, and the task's own events. A note on the task
    records the old id. Commit trailers already written keep the old id, and another project's
    waits_on naming it must be changed in that project.
    """
    rt = runtime(ctx)
    store = rt.store()
    docs = DocStore(store.paths.docs, rt.settings.doc_prefix)
    project = rt.wait_context().own_project
    redact = redactor(OutputMode(rt.settings.verify_output))
    with store.transaction(rt.settings.actor, redact=redact) as tx:
        moved = renumber(tx, task_id)
        files = move_files(tx, store.paths, docs, moved)
    warning = _waits_warning(project, moved)
    data: dict[str, Any] = {
        "id": moved.new,
        "was": moved.old,
        "status": str(moved.task.status),
        "title": moved.task.title,
        "rewritten": moved.rewritten,
        "docs": files.docs,
        "events": files.events,
    }
    if warning is not None:
        data["warnings"] = [warning]
    drop_empty(data, ("rewritten", "docs"))
    rt.emitter.ok(data, _summary(moved, files, warning), brief=moved.new)
