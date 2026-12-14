"""The `status` command: check that URLs answer, as a table or as JSON. A worked "add a command".

    cp .claude/skills/python-cli-typer/reference/status.py src/<package>/
    cp .claude/skills/python-cli-typer/reference/test_status.py tests/
    # and register it in cli.py — see "Add a command" in SKILL.md

It has the shape every command here should have, the same as the scaffold's `about`:

- `http_url` validates each argument as typer parses it, and `positive_seconds` the `--timeout`:
  a bad one is a usage error, exit 2, through typer's own message, before any work starts.
  typer passes an omitted option's default through its parser too, as the default's own type,
  so `positive_seconds` takes `str | float` and returns a float unchanged.
- `probe` and `probe_all` do the work. They take the client as a parameter, so a test passes one
  backed by `httpx.MockTransport`, and a debugger can call them with literal arguments.
- `build_status_table` renders the table; `emit` in `output.py` writes it, or the JSON.
- `status_command` only resolves settings, builds the client, delegates and raises on failure.

A URL that cannot be reached is part of the result, not a crash. When some fail, every result
still goes to stdout and the command exits 3, `PARTIAL`; when all fail there is nothing worth
printing, so stdout stays empty, stderr names each failure and the command exits 1. Either way
`tool status ... && deploy` stops.
"""

import math
from typing import Annotated

import httpx
import typer
from loguru import logger
from pydantic import BaseModel
from rich.table import Table

from .config import load_settings
from .errors import PARTIAL, CliError
from .http_client import build_client
from .options import OutputOption, global_options
from .output import emit

DEFAULT_TIMEOUT_SECONDS = 10.0
FIRST_ERROR_STATUS = 400
URL_SCHEMES = ("http://", "https://")


class Probe(BaseModel):
    """One URL's result. Also the shape of each object in the JSON output."""

    url: str
    status: int | None
    ok: bool
    error: str | None = None


def http_url(raw: str) -> str:
    """Return `raw` if it is an http(s) URL. typer calls this for each URL argument.

    `typer.BadParameter` is a usage error: typer prints "Invalid value for 'URL': ..." after the
    usage line and exits 2. Any other exception here would be a crash, not a usage error.

    Args:
        raw: The argument as typed.

    Returns:
        `raw`, unchanged.

    Raises:
        typer.BadParameter: If `raw` does not start with `http://` or `https://`.
    """
    if not raw.startswith(URL_SCHEMES):
        msg = f"expected an http:// or https:// URL, got {raw!r}"
        raise typer.BadParameter(msg)
    return raw


def positive_seconds(raw: str | float) -> float:
    """Return `raw` as a number of seconds above zero. typer calls this for `--timeout`.

    When `--timeout` is omitted, typer calls this with the default, `10.0`, not `"10.0"`: a value
    already of the target type is returned as it is.

    Args:
        raw: The option as typed, or its default.

    Returns:
        The number of seconds.

    Raises:
        typer.BadParameter: If `raw` is not a number, or is not above zero and finite.
    """
    if isinstance(raw, float):
        return raw
    try:
        seconds = float(raw)
    except ValueError as exc:
        msg = f"expected a number of seconds such as 2.5, got {raw!r}"
        raise typer.BadParameter(msg) from exc
    if not 0 < seconds < math.inf:
        msg = f"expected a number of seconds above zero, got {raw!r}"
        raise typer.BadParameter(msg)
    return seconds


def probe(client: httpx.Client, url: str) -> Probe:
    """Request `url` once and report what came back, including a failure to connect.

    Args:
        client: The client to send the request with.
        url: The URL to request.

    Returns:
        A `Probe` holding the status code, or the error when nothing answered.
    """
    try:
        response = client.get(url)
    except httpx.TransportError as exc:
        logger.opt(exception=exc).debug("{} could not be reached", url)
        return Probe(url=url, status=None, ok=False, error=f"{type(exc).__name__}: {exc}")
    return Probe(url=url, status=response.status_code, ok=response.status_code < FIRST_ERROR_STATUS)


def probe_all(client: httpx.Client, urls: list[str]) -> list[Probe]:
    """Probe each URL in turn. Sequential on purpose: see the concurrency reference to fan out.

    Args:
        client: The client to send the requests with.
        urls: The URLs to request.

    Returns:
        One `Probe` per URL, in the order given.
    """
    results: list[Probe] = []
    for url in urls:
        results.append(probe(client, url))  # one breakpoint per URL
    return results


def build_status_table(probes: list[Probe]) -> Table:
    """Return one row per URL.

    Args:
        probes: The results to show.

    Returns:
        A table of URL, status and verdict.
    """
    table = Table()
    table.add_column("URL")
    table.add_column("Status", justify="right")
    table.add_column("Result")
    for result in probes:
        status = "-" if result.status is None else str(result.status)
        verdict = "ok" if result.ok else (result.error or "failed")
        table.add_row(result.url, status, verdict)
    return table


def describe_failures(probes: list[Probe]) -> str:
    """Return each failed URL with what went wrong, e.g. `https://x/ (404)`, joined by `; `.

    Args:
        probes: The results to read; those that are ok are skipped.

    Returns:
        The failures as one line, empty when none failed.
    """
    parts: list[str] = []
    for result in probes:
        if not result.ok:
            parts.append(f"{result.url} ({result.error or result.status})")
    return "; ".join(parts)


def status_command(
    ctx: typer.Context,
    urls: Annotated[
        list[str],
        typer.Argument(parser=http_url, metavar="URL", help="One or more URLs to check."),
    ],
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            parser=positive_seconds,
            metavar="SECONDS",
            help="How long to wait for each URL.",
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    output: OutputOption = None,
) -> None:
    """Check that each URL answers without an error status."""  # noqa: DOC501 - a command's docstring is its --help
    settings = load_settings(global_options(ctx), output=output)
    with build_client(timeout=httpx.Timeout(timeout)) as client:
        probes = probe_all(client, urls)
    failed = [result for result in probes if not result.ok]
    if len(failed) == len(probes):
        msg = f"no URL answered: {describe_failures(probes)}"
        raise CliError(msg, hint="check the URLs and the network; -v logs each request")
    emit(probes, settings.output, build_status_table)
    if failed:
        msg = f"{len(failed)} of {len(probes)} URLs failed: {describe_failures(probes)}"
        raise CliError(msg, exit_code=PARTIAL)
