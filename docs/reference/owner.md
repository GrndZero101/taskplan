# The owner: questions, decisions and checkpoints

How an agent asks, and how the owner answers and approves.

## Questions and decisions

In an unattended run an agent must not stop to ask the owner anything. It proceeds on its own
recommendation and records the question, or, when it cannot proceed, blocks on a decision:

```bash
tp ask T-0007 "Which rounding: half up or half even?"   # question 1; the status is unchanged
tp block T-0007 --needs-decision --reason "rounding"    # needs an open question on the task
tp answer T-0007 1 "half up"                            # the owner's answer, at the next stop
tp unblock T-0007                                       # refused while a question is open
tp questions --open                                     # every unanswered question in the store
```

Each question keeps `{n, ts, actor, text, answer, answered_at, answered_by}`, numbered from 1 per
task. `tp answer` has no terminal rule: in an attended session the agent records what the owner
said. `--needs-decision` sets `needs_decision`, and `tp unblock` of such a task refuses with
`E_OPEN_QUESTIONS`, listing them, until each is answered; unblocking clears the flag.
`tp status` reports `needs_decision` and `open_questions`, the SessionStart brief lists the tasks
under "Needs a decision", `tp next` exiting 3 names them in `details.needs_decision` beside
`awaiting_approval`, and the Stop hook treats them as it treats a checkpoint: not remaining work,
and named in its message.

`needs_decision` is the one rule in 0.3.0 held in data that an older `tp` would mishandle: it would
unblock the task past its open questions. So it registers the store feature `needs-decision` (see
[Store features](store.md#store-features-and-the-version-floor)), and a store using it needs 0.3.0
or later to write to.

**Decisions.** A question with two or three options is a decision: the owner picks one, takes the
agent's recommendation, or hands it back to the agent, and nobody types a free-form answer.

```bash
tp ask T-0012 "Which session store?" \
  --option "Redis: a new service to run" \
  --option "Postgres table: one migration, slower under load" \
  --recommend b --context "Sessions are read on every request."   # decision 1, provisional
tp decisions                       # what waits on the owner, blocking first; --all-projects, --all
tp decide T-0012 1 a               # the owner picks a
tp decide T-0012 1 --recommended   # ... or takes the recommendation
tp decide T-0012 1 --agent         # ... or hands it to the agent
tp decide T-0012 1 b --note "why"  # the agent settles one handed to it; --note is required
tp question decide T-0012:1 M-0004:all --recommended   # several at once, all or none
tp answer T-0012 1 "Redis, but managed"   # an answer in the owner's own words
```

Several decisions settle in one call as targets `ID:N`, or `ID:all` for every decision on ID still
waiting on the owner (a word, so neither a POSIX shell nor PowerShell expands it), then
`--recommended`, `--agent` or one key that applies to each. Every target is checked in one
transaction: one that is malformed, unknown, lacks the key or has nothing waiting settles nothing,
and the error names it (`details.target`). The targets must all be in one project. With JSON,
`data.settled` holds an entry per decision settled.

Each `--option` is `label: cost`, keyed `a`, `b`, `c` in order. A decision is **provisional** by
default: the agent proceeds on its recommendation (`--recommend`, required), which is in force until
the owner settles it. `--blocking` instead blocks the item until it is settled, and needs no
recommendation. Settling the last decision an item waits on unblocks it, in the same write.

Settling records a `resolution` (`via`: `owner`, `recommended`, `agent` or `custom`, with the
actor and time) and answers the question with the option's text, so `tp questions` and older
views still read. When the owner picks another option than the one in force and the item is already
done, `tp` adds a rework task under the item's milestone (the Inbox, when that is closed or the
Parked one), and names it in `rework`. While a decision handed to the agent is unsettled,
`tp done` refuses the item with `E_OPEN_DECISION`.

`tp decisions` gives one card per decision: the question, its context, each option with its cost
and the recommended one marked, the mode, and what settling it frees. `tp status`, `tp mine` and
the SessionStart brief count them, the brief naming each blocking one. In `tp ui`, tab 5 lists
them, and `n` on a decision offers its options, the recommendation, the agent and a custom answer.
Storing a decision registers the store feature `decisions`, so a store using one needs 0.9.0 to
write to.

## Checkpoints

A checkpoint (`tp add "Review the phase" --kind checkpoint`) is a task only a person closes: a
review, a sign-off, a point where an unattended run must stop until its owner has looked. It is
never ready, so `tp next` never hands it out, and `tp start` and `tp done` refuse it with
`E_TRANSITION`. Tasks and milestones that depend on it, or a milestone it belongs to, wait for it
as for any task.

`tp approve C-0001 [--note TEXT]` closes it: status `done`, and an `approval` record of the time,
the actor, `git config user.name` read at that moment, and the note. A verify command on a
checkpoint runs first as a precondition (that the review page exists, say), and a failure refuses
the approval. Once a checkpoint's own dependencies are done it is *awaiting approval*: `tp status`
lists it in `awaiting_approval`, the SessionStart brief under "Awaiting approval", and `tp next`
exits 3 naming it in the error's `details`, so a workflow script can tell "finished" from "waiting
for a person". The Stop hook lets Claude stop and tells the user which checkpoints wait.

**Checkpoints after sensitive work.** With `checkpoint_after_tags = ["calc"]`, work carrying one
of those tags needs a person's review after it. `tp check` reports `missing-checkpoint` for a
milestone with such a child and no checkpoint depending on the milestone, and for such a task
outside any milestone that no checkpoint depends on; `tp add --from-file` prints the same as
warnings (in `data.warnings` with `--json`) and still exits 0. The check reads stored tags, so a
plan is checked as written. A task can also become sensitive only at `tp done`, through a tag the
path rules imply: with `auto_checkpoint = true` (default false), `tp done` then adds, in the same
transaction, a checkpoint titled `Review <milestone>: work tagged <tag>` depending on the milestone
(or on the task, outside one), makes every open task or milestone that depended on the milestone
depend on it too, and names it in `added_checkpoint`; without it, `tp done` adds a
`missing-checkpoint` warning to its output.

`tp approve`, and `tp reopen`, `tp cancel` or `tp edit --rm-dep` of a checkpoint, refuse with
`E_USAGE` unless stdin is a terminal, which an agent's tool shell is not. On Windows it must be a
real console (Windows Terminal, PowerShell, cmd); Git Bash's mintty is not one, so run
`winpty tp approve ...` there. `tp init --claude` also
denies the agent `Bash(tp approve *)` and `Bash(tp reopen *)`, and the same behind a leading
global option (`Bash(tp -* approve *)`, which catches `tp --json approve C-0001`). A deny rule
matches the command as written, so it never stops `bash -c "tp approve ..."`; the terminal check
does. Set `approve_requires_tty = false` to drop the terminal check, as the tests do.

**This is a guardrail, not authentication.** The terminal check and the deny rules stop an agent
drifting past a checkpoint, or being talked into closing it. They do not stop a determined one
that opens a shell with a terminal, or edits `.plan/tasks.jsonl` (which `tp check` then reports as
`unapproved-checkpoint`). When it matters who approved, read `tp log --task C-0001`.

**Steps for the person.** A checkpoint is the owner's work, so its description is a runbook: what it
unblocks and how long it takes, numbered steps with copy-paste commands or click paths, how to tell
it is done, and the `tp approve` line to report back. The skill gives agents the format and tells
them to check external steps against current documentation. `tp check`, `tp add` and `tp edit` warn
`no-steps` (in `data.warnings` with `--json`, exit 0) for an open checkpoint whose description has
no `## Steps` heading or deeper, and `tp show` renders descriptions as markdown, links with their
URLs. A plain-text description is re-flowed as markdown would be; `--json` keeps the raw text.
