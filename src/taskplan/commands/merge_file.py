"""`tp merge-file tasks|events BASE OURS THEIRS`: git's merge driver for the two plan files.

Git runs it as `tp merge-file tasks %O %A %B` (or `events`): the common ancestor, our version and
theirs. It reads the three files (`_read_side`), merges them (`merge_tasks.merge_tasks_text` or
`merge_events.merge_events_text`) and writes the result over OURS (`store.atomic_write_text`),
exiting 0. A failure raises `TpError` before anything is written, so OURS is left as it was and
the exit code is 1, which git reads as a conflict. It needs no store: git hands it plain files.
"""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from ..errors import ErrorCode, TpError
from ..merge_events import merge_events_text
from ..merge_sides import MergedFile, Sides
from ..merge_tasks import merge_tasks_text
from ..options import runtime
from ..store import atomic_write_text


class PlanFile(StrEnum):
    """Which plan file a merge is of: each has its own merge."""

    tasks = "tasks"
    events = "events"


PlanFileArg = Annotated[
    PlanFile, typer.Argument(help="tasks or events: which plan file.", show_default=False)
]
BaseArg = Annotated[Path, typer.Argument(help="The common ancestor's version (%O).")]
OursArg = Annotated[
    Path, typer.Argument(help="Our version (%A); the merged file is written over it.")
]
TheirsArg = Annotated[Path, typer.Argument(help="Their version, the incoming branch's (%B).")]


def merge_file_command(
    ctx: typer.Context, plan_file: PlanFileArg, base: BaseArg, ours: OursArg, theirs: TheirsArg
) -> None:
    """Merge two branches' versions of a plan file; git's merge driver for .plan/*.jsonl.

    Writes the merged file over OURS and exits 0. When both branches added a different task
    under one id it exits 1, leaves OURS as it was, and names `tp store renumber ID` to run on the
    incoming branch.
    """
    rt = runtime(ctx)
    paths = Sides(base, ours, theirs)
    texts = Sides(_read_side(base), _read_side(ours), _read_side(theirs))
    merged = _merge(plan_file, texts, paths)
    atomic_write_text(ours, merged.text)
    data = {
        "file": str(plan_file),
        "path": str(ours),
        "lines": merged.lines,
        "decided": merged.decided,
    }
    summary = f"merged {plan_file}: {merged.lines} line(s)"
    if merged.decided:
        summary += f"; chose the later change, and noted it, on {', '.join(merged.decided)}"
    rt.emitter.ok(data, Text(summary), brief=str(ours))


def _merge(plan_file: PlanFile, texts: Sides[str], paths: Sides[Path]) -> MergedFile:
    """Return the merge of three versions of `plan_file`."""
    if plan_file is PlanFile.events:
        return merge_events_text(texts, paths)
    return merge_tasks_text(texts, paths)


def _read_side(path: Path) -> str:
    """Return one version's text.

    Raises:
        TpError: `E_USAGE` when the file cannot be read.
    """
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TpError(
            ErrorCode.E_USAGE,
            f"cannot read {path}: {exc}",
            details={"path": str(path)},
            hint="git passes the three versions as %O %A %B; check the driver's command line",
        ) from exc
