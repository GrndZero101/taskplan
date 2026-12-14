"""The `summary` command: requests, server errors and p95 duration per service. A worked data command.

    uv add polars
    cp .claude/skills/python-data/reference/summary.py src/<package>/
    cp .claude/skills/python-data/reference/test_summary.py tests/
    # and register it in cli.py — see "Recipe: add a data command" in the python-data skill

It reads a CSV or parquet file of request records — `service`, `status`, `duration_ms` — and has
the shape every command here has:

- `csv_or_parquet_file` validates the argument as typer parses it: a missing file or another format
  is a usage error, exit 2, before any work starts.
- `scan_records` reads lazily with the schema fixed, never inferred. `summarize` is the pipeline:
  each stage a name, collected once. Both are plain functions over polars frames, so a test passes
  a five-row frame and a debugger can call them with literal arguments.
- `build_summary_table` renders the table; `emit` in `output.py` writes it, or the JSON,
  which a frame gives as `pl.DataFrame.to_dicts`.
- `summary_command` only resolves settings, delegates and raises `CliError` for a bad file, exit 1.
"""

from pathlib import Path
from typing import Annotated

import polars as pl
import typer
from rich.table import Table

from .config import load_settings
from .errors import CliError
from .options import OutputOption, global_options
from .output import emit

FIRST_SERVER_ERROR = 500
SUFFIXES = (".csv", ".parquet")
# The input's shape, declared rather than inferred: inference reads a sample, so one file's integer
# column can be another's float, silently.
RECORD_SCHEMA = pl.Schema({"service": pl.String, "status": pl.Int64, "duration_ms": pl.Float64})
# The output's shape. A test asserts it, which catches the dtype drift a value comparison misses.
SUMMARY_SCHEMA = pl.Schema({
    "service": pl.String,
    "requests": pl.UInt32,
    "errors": pl.UInt32,
    "p95_ms": pl.Float64,
})


def csv_or_parquet_file(raw: str) -> Path:
    """Return `raw` as a path if it is an existing .csv or .parquet file. typer calls this.

    Args:
        raw: The argument as typed.

    Returns:
        `raw` as a `Path`.

    Raises:
        typer.BadParameter: If it is another format, or not an existing file.
    """
    path = Path(raw)
    if path.suffix.lower() not in SUFFIXES:
        msg = f"expected a .csv or .parquet file, got {raw!r}"
        raise typer.BadParameter(msg)
    if not path.is_file():
        msg = f"{raw!r} does not exist or is not a file"
        raise typer.BadParameter(msg)
    return path


def scan_records(path: Path) -> pl.LazyFrame:
    """Scan the records in `path` lazily. Nothing is read until the result is collected.

    Columns are matched by name, in any order, and any others are ignored. A CSV's `schema=` would
    match them by position instead, mislabelling a file whose columns come in another order.

    Args:
        path: A .csv or .parquet file of request records.

    Returns:
        A lazy frame of the `RECORD_SCHEMA` columns.
    """
    if path.suffix.lower() == ".csv":
        scan = pl.scan_csv(path, schema_overrides=RECORD_SCHEMA)
        return scan.select(list(RECORD_SCHEMA))
    return pl.scan_parquet(path, schema=RECORD_SCHEMA, extra_columns="ignore")


def summarize(records: pl.LazyFrame) -> pl.DataFrame:
    """Return one row per service, in service order: requests, 5xx responses and p95 duration.

    Each stage is a name, so a breakpoint can inspect any of them with `.head().collect()`.

    Args:
        records: The request records, as `scan_records` returns them.

    Returns:
        A frame in `SUMMARY_SCHEMA`.
    """
    server_errors = (pl.col("status") >= FIRST_SERVER_ERROR).sum()
    p95 = pl.col("duration_ms").quantile(0.95, interpolation="nearest")
    per_service = records.group_by("service").agg(
        pl.len().alias("requests"),
        server_errors.alias("errors"),
        p95.alias("p95_ms"),
    )
    ordered = per_service.sort("service")  # group_by's order is not guaranteed
    return ordered.collect()


def build_summary_table(summary: pl.DataFrame) -> Table:
    """Return one row per service, numbers right-aligned.

    Args:
        summary: The frame `summarize` returns.

    Returns:
        A table of service, requests, 5xx count and p95 duration.
    """
    table = Table()
    table.add_column("Service")
    table.add_column("Requests", justify="right")
    table.add_column("5xx", justify="right")
    table.add_column("p95 ms", justify="right")
    for service, requests, errors, p95_ms in summary.iter_rows():
        table.add_row(service, str(requests), str(errors), f"{p95_ms:.1f}")
    return table


def summary_command(
    ctx: typer.Context,
    records: Annotated[
        Path,
        typer.Argument(
            parser=csv_or_parquet_file,
            metavar="FILE",
            help="A .csv or .parquet file with service, status and duration_ms columns.",
        ),
    ],
    output: OutputOption = None,
) -> None:
    """Summarize request records per service: requests, server errors and p95 duration."""  # noqa: DOC501 - a command's docstring is its --help
    settings = load_settings(global_options(ctx), output=output)
    try:
        summary = summarize(scan_records(records))
    except pl.exceptions.PolarsError as exc:
        msg = f"could not summarize {records}: {exc}"
        raise CliError(msg, hint="the file needs service, status and duration_ms columns") from exc
    emit(summary, settings.output, build_summary_table, as_data=pl.DataFrame.to_dicts)
