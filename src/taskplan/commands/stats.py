"""`tp store stats`: per-group measures of closed tasks, for reviewing models and roles (read-only)."""

from datetime import UTC, datetime
from typing import Annotated

import typer
from rich.table import Table

from ..options import expand_id, runtime
from ..stats import GroupStats, StatsQuery, compute_stats

ByOption = Annotated[
    str | None,
    typer.Option("--by", help="Group by tag, kind, parent, actor (who closed it) or meta:KEY."),
]
SinceOption = Annotated[
    datetime | None, typer.Option("--since", help="Only tasks closed at or after this (UTC).")
]
RunOption = Annotated[
    str | None, typer.Option("--run", help="Only tasks closed in this run.", callback=expand_id)
]


def _seconds(value: float | None) -> str:
    """Return a duration in seconds as a short human string."""
    if value is None:
        return "-"
    minutes, seconds = divmod(int(value), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{seconds:02d}s"


def _table(groups: list[GroupStats], meta_keys: list[str]) -> Table:
    """Return the measures as a table for a person."""
    table = Table(show_edge=False, pad_edge=False)
    columns = ["Group", "Closed", "Median", "Total", "Rounds", "Failed sign-offs", "Skipped"]
    for column in [*columns, *meta_keys]:
        table.add_column(column, overflow="fold")
    for group in groups:
        sums = [f"{group.meta[key].total:g}" for key in meta_keys]
        table.add_row(
            group.group,
            str(group.closed),
            _seconds(group.median_s),
            _seconds(group.total_s),
            str(group.rounds_total),
            str(group.failed_signoffs),
            str(group.skipped_verifies),
            *sums,
        )
    return table


def stats_command(
    ctx: typer.Context,
    *,
    by: ByOption = None,
    since: SinceOption = None,
    run: RunOption = None,
) -> None:
    """Measure closed tasks per group: count, time taken, fix rounds, failed sign-offs, meta sums."""
    rt = runtime(ctx)
    store = rt.store()
    tasks = {task.id: task for task in store.load_tasks()}
    cutoff = since if since is None or since.tzinfo else since.replace(tzinfo=UTC)
    meta_keys = list(rt.settings.stats_meta_keys)
    query = StatsQuery(by=by, since=cutoff, run=run, meta_keys=tuple(meta_keys))
    groups = compute_stats(tasks, store.load_events(), query)
    data = {"by": by, "since": cutoff, "run": run, "groups": groups}
    rt.emitter.ok(data, _table(groups, meta_keys), brief="\n".join(g.group for g in groups))
