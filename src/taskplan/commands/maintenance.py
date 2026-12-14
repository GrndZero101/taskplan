"""`tp store scrub-output`: blank the verify output tails already stored in `tasks.jsonl`.

For a store switching `verify_output` from `store` to `local` or `none`. Each task whose
`last_verify` holds a tail is rewritten without it, one event per task, the tail redacted from the
event itself (`verify_output.redact_diff`). In `local` mode the tail moves to the task's file in
`.plan/.verify/` instead of being lost. It cannot rewrite `events.jsonl`, which is append-only:
tails logged there before stay in it, and in git history.
"""

import typer
from rich.text import Text

from ..models import id_sort_key
from ..options import runtime
from ..verify_output import OutputMode, redact_diff, scrub

STORE_MODE_NOTE = (
    'verify_output is "store", so the next verify run stores a tail again; '
    'set verify_output = "local" or "none" in .plan/config.toml'
)


def scrub_output_command(ctx: typer.Context) -> None:
    """Blank stored verify output tails (local mode keeps them in .plan/.verify/)."""
    rt = runtime(ctx)
    store = rt.store()
    mode = OutputMode(rt.settings.verify_output)
    scrubbed: list[str] = []
    with store.transaction(rt.settings.actor, redact=redact_diff) as tx:
        for task_id in sorted(tx.tasks, key=id_sort_key):
            updated = scrub(tx.tasks[task_id], mode, store.paths)
            if updated is None:
                continue
            tx.replace(updated, "scrub-output")
            scrubbed.append(task_id)
    note = STORE_MODE_NOTE if mode is OutputMode.store else None
    data = {"scrubbed": scrubbed, "verify_output": str(mode), "note": note}
    summary = f"scrubbed {len(scrubbed)} output tail(s)" + (
        f": {', '.join(scrubbed)}" if scrubbed else ""
    )
    human = Text(summary + (f"\n{note}" if note else ""))
    rt.emitter.ok(data, human, brief="\n".join(scrubbed))
