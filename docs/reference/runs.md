# Runs, measures and verify output

What an unattended stretch of work did, and what its verify commands printed.

## Runs and review pages

An unattended run ends at a stop, and its owner needs one page saying what happened. Bracket the
run:

```bash
tp run start --label "phase 3"           # opens R-0001; one run at a time (E_RUN_OPEN)
# ... the run's agents work; every event now carries "run": "R-0001"
tp run end --reason "checkpoint C-0004 waits"
tp run show R-0001                       # the report; --json for its data
tp export run R-0001 -o docs/review/R-0001.md
tp run list
```

Runs live in `.plan/runs.jsonl`, `{id, label, started_at, ended_at, actor, end_reason}` (prefix
setting `run_prefix`, default `R`); the file exists only once a run has started. `tp run show`
reports, from the events carrying the run's id: the tasks started and closed, each closed one with
its `merged_in`; the fix rounds failed; sign-offs by role and result; questions asked, with their
answers now, and tasks blocked on a decision; checkpoints added; skipped verifies; and what waits
for a person now: checkpoints awaiting approval, tasks needing a decision, blocked tasks.
`tp export run` renders the same as markdown, a draft review page a project can extend with its
own sections; the same store gives the same page.

## Measures

`tp stats [--by tag|kind|parent|actor|meta:KEY] [--since DATE] [--run ID]` measures closed tasks per
group: how many closed, the median and total time from `started_at` to `done_at` (tasks never
started are not timed), fix rounds (median and total), failed sign-offs, skipped verifies, and the
sum of each numeric `meta` key named in `stats_meta_keys`, such as `["tokens", "cost"]`. A `meta`
value that does not parse as a decimal is left out and counted under `ignored`. `--by actor` groups
by the actor of the event that closed each task, so a project setting `TP_ACTOR` to a role and
model, such as `builder/model-a`, gets numbers per role. `--run` counts only the tasks closed in
that run. Record a number with `tp edit ID --meta tokens=12345`.

## Verify output and private data

Each verify run records the last 4,000 characters of its output. By default
(`verify_output = "store"`) they go in `last_verify.output_tail` in `tasks.jsonl`, and so in the
change logged to `events.jsonl`, which is append-only and committed: once there, the output is in
git history for good. Where test output can carry values that must not enter the repository:

- `verify_output = "local"` writes the tail to `.plan/.verify/<ID>.txt` instead, which
  `.plan/.gitignore` lists. `last_verify` keeps the exit code, duration and timeout, an empty
  `output_tail`, and `output_file` naming the file.
- `verify_output = "none"` keeps no tail at all; `last_verify` has `output_dropped: true`.

In every mode the tail is still in `E_VERIFY_FAILED`'s `details` on stdout, which is not
committed, so an agent can still see why a verify failed. Exports and `tp show` say where the
output is. In the two private modes, events redact any tail they would copy, such as the old one
a task stored before the switch. `tp scrub-output` blanks the tails already in `tasks.jsonl`, one
event per task (in `local` mode it moves each to its file); it cannot rewrite the history of
`events.jsonl`, or of git. `tp init` adds `.verify/` to an existing store's `.plan/.gitignore`.

Notes are committed too, so a note holds no data values either.
