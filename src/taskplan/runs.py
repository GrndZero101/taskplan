"""Runs: an unattended stretch of work, from `tp run start` to `tp run end`.

A run is a line of `.plan/runs.jsonl`, `{id, label, started_at, ended_at, actor, end_reason}`; the
file exists only once a run has been started, so a store that never uses runs is unchanged. While a
run is open every event carries `run` (`Store.transaction` reads the open run), which is how
`run_report.py` later finds what happened in it. One run at a time: `start_run` refuses a second
with `E_RUN_OPEN`, and `end_run` refuses when none is open.

Each writes under the store's lock: the whole file, rewritten atomically, and one event,
`run.start` or `run.end`, which carries the run's id.
"""

from collections.abc import Callable
from datetime import datetime

from .errors import ErrorCode, TpError
from .models import Event, Run
from .store import Store, atomic_write_text, dump_line, open_run_id


def _write_runs(store: Store, runs: list[Run]) -> None:
    """Rewrite `runs.jsonl` with `runs`, one per line; the caller holds the lock."""
    lines = [dump_line(run.model_dump(mode="json")) for run in runs]
    atomic_write_text(store.paths.runs, "".join(f"{line}\n" for line in lines))


def _event(run: Run, action: str, actor: str, stamp: datetime) -> Event:
    """Return the event recording a run starting or ending."""
    after = {"label": run.label} if action == "run.start" else {"end_reason": run.end_reason}
    return Event(ts=stamp, actor=actor, action=action, target=run.id, after=after, run=run.id)


def start_run(
    store: Store, actor: str, label: str | None, prefix: str, now: Callable[[], datetime]
) -> Run:
    """Open a new run, refusing while another is open.

    Args:
        store: The store to write the run to.
        actor: Who starts the run.
        label: A free-text label for the run, or `None`.
        prefix: The id prefix for the new run.
        now: The clock.

    Returns:
        The new run.

    Raises:
        TpError: `E_RUN_OPEN` when a run is still open.
    """
    store.ensure_writable()
    with store.locked():
        runs = store.load_runs()
        current = open_run_id(runs)
        if current is not None:
            raise TpError(
                ErrorCode.E_RUN_OPEN,
                f"run {current} is still open",
                details={"run": current},
                hint=f'end it first: tp run end --reason "why it stopped" ({current})',
            )
        stamp = now()
        (run_id,) = store.ids.reserve([prefix], [item.id for item in runs])
        run = Run(
            id=run_id,
            label=(label or "").strip() or None,
            started_at=stamp,
            actor=actor,
        )
        _write_runs(store, [*runs, run])
        store.append_events([_event(run, "run.start", actor, stamp)])
    return run


def end_run(store: Store, actor: str, reason: str | None, now: Callable[[], datetime]) -> Run:
    """Close the open run, recording why it stopped.

    Args:
        store: The store holding the run.
        actor: Who ends the run.
        reason: Why it stopped, or `None`.
        now: The clock.

    Returns:
        The run, now ended.

    Raises:
        TpError: `E_USAGE` when no run is open.
    """
    store.ensure_writable()
    with store.locked():
        runs = store.load_runs()
        current = open_run_id(runs)
        if current is None:
            raise TpError(
                ErrorCode.E_USAGE,
                "no run is open",
                hint='start one with `tp run start --label "..."`',
            )
        stamp = now()
        index = [run.id for run in runs].index(current)
        ended = runs[index].model_copy(
            update={"ended_at": stamp, "end_reason": (reason or "").strip() or None}
        )
        _write_runs(store, [*runs[:index], ended, *runs[index + 1 :]])
        store.append_events([_event(ended, "run.end", actor, stamp)])
    return ended


def find_run(store: Store, run_id: str) -> Run:
    """Return the run called `run_id`, or raise `E_NOT_FOUND`.

    Args:
        store: The store to search.
        run_id: The run's id.

    Returns:
        The run.

    Raises:
        TpError: `E_NOT_FOUND` when no run has the id.
    """
    for run in store.load_runs():
        if run.id == run_id:
            return run
    raise TpError(
        ErrorCode.E_NOT_FOUND,
        f"no run with id {run_id}",
        details={"id": run_id},
        hint="list the runs with `tp run list`",
    )
