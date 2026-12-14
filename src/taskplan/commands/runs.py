"""`tp run start|end|show|list`: group an unattended run's events, and report on it.

`tp store export run ID` (in `export.py`) renders the same report as a markdown review page.
"""

from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from ..models import utc_now
from ..options import Runtime, expand_id, runtime
from ..render.mdtext import minute
from ..render.runmd import run_markdown
from ..run_report import RunReport, run_report
from ..runs import end_run, find_run, start_run

runs_app = typer.Typer(no_args_is_help=True, help="Runs: what an unattended stretch of work did.")

RunIdArg = Annotated[
    str, typer.Argument(help="Run id, e.g. R-0001.", show_default=False, callback=expand_id)
]
LabelOption = Annotated[str | None, typer.Option("--label", help="What the run is for.")]
EndReasonOption = Annotated[str | None, typer.Option("--reason", help="Why the run stopped.")]


def build_report(rt: Runtime, run_id: str) -> RunReport:
    """Return the report on run `run_id`, from the store and, when there is one, git.

    Args:
        rt: The command's runtime.
        run_id: The run's id.

    Returns:
        The run's report.
    """
    store = rt.store()
    run = find_run(store, run_id)
    tasks = {task.id: task for task in store.load_tasks()}
    return run_report(run, store.load_events(), tasks, rt.commit_index())


@runs_app.command("start")
def run_start_command(ctx: typer.Context, *, label: LabelOption = None) -> None:
    """Open a run: every event until `tp run end` carries its id."""
    rt = runtime(ctx)
    prefix = rt.settings.run_prefix
    run = start_run(rt.store(), rt.settings.actor, label, prefix, utc_now)
    rt.emitter.ok(run, Text(f"{run.id} started"), brief=run.id)


@runs_app.command("end")
def run_end_command(ctx: typer.Context, *, reason: EndReasonOption = None) -> None:
    """Close the open run, recording why it stopped."""
    rt = runtime(ctx)
    run = end_run(rt.store(), rt.settings.actor, reason, utc_now)
    rt.emitter.ok(run, Text(f"{run.id} ended"), brief=run.id)


@runs_app.command("show")
def run_show_command(ctx: typer.Context, run_id: RunIdArg) -> None:
    """Report what a run did: tasks closed, rounds, sign-offs, questions, and what waits now."""
    rt = runtime(ctx)
    report = build_report(rt, run_id)
    rt.emitter.text(report, run_markdown(report))


@runs_app.command("list")
def run_list_command(ctx: typer.Context) -> None:
    """List every run, oldest first."""
    rt = runtime(ctx)
    runs = rt.store().load_runs()
    table = Table(show_edge=False, pad_edge=False)
    for column in ("ID", "Label", "Started", "Ended", "Reason"):
        table.add_column(column, overflow="fold")
    for run in runs:
        ended = minute(run.ended_at) if run.ended_at else "open"
        table.add_row(run.id, run.label or "", minute(run.started_at), ended, run.end_reason or "")
    rt.emitter.ok(runs, table, brief="\n".join(run.id for run in runs))
