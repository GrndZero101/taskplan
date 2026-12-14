# A cheaper agent loop and plans that merge: Design

## Why

Measured on 2026-12-08 across the ten stores on the owner's host (484 tasks, 231 closed), `tp`
costs an agent more tokens than a markdown plan within one session, and cannot be written from two
branches at once. Sizes are output characters divided by 3.6 for JSON and 4 for prose.

| What an agent reads | Tokens today | Target |
|---|---|---|
| The skill, each session | 5,900 | 1,500 for the core |
| One task loop: `status`, `next`, `start`, `note`, `verify`, `done` | 2,500 | 800 |
| `tp list` in JSON, 91 tasks | 43,600 | 1,000 for the open ones |
| Calls per task | 6 to 7 | 3 to 4 |

Three causes. Every write command echoes the whole task, so one loop reads the task five times.
The skill is one 23.6 KB file, loaded whole for rules most sessions never use. And each call is a
model turn that reads the whole context again, so the number of calls costs more than their size.

Separately: ids come from the highest one in the checkout, and `events.jsonl` is appended to, so
two branches that both touch the plan always conflict on merge, and may both create `T-0092`.

Found while measuring: `tp verify` on a done task writes to the store, dirtying a clean tree; an
empty `TP_PROJECT` counts as set; the not-found hint tells an agent to run `tp list`, the largest
output there is; and 69 of this repository's 321 commits are `chore(plan): close ...`.

## Decisions for the owner

Each is recorded with `tp ask` on the item it belongs to, provisional on the recommendation here.

| Decision | Recommended |
|---|---|
| Lean output by default, or opt-in? | Default, with `--full` to get 0.9.0's output back. |
| `tp list` with no filter | Open tasks only; `--all` for every status. |
| How far to go on parallel branches | Repository ids, a merge driver, and `tp renumber`. |
| One commit per task | `tp done --fold-plan` amends the work commit. |

## Lean output

0.10.0 changes what `--json` writes. The envelope, the error object and the exit codes stay.
Human and `--quiet` output stay. A new global setting, `full` (`--full`, `TP_FULL=1`, anywhere on
the line like the other global flags), makes every command write the objects 0.9.0 wrote: whole
tasks, the whole task from a write command, whole tasks from `tp list`. It does not bring back
`tp list`'s 0.9.0 selection: with no status filter it still lists the open tasks (below). It is
the way out for a script that reads a field this design drops.

Without `--full`, a task object omits each field that is null, an empty string, an empty list or
an empty mapping. `id`, `title`, `kind` and `status` are always there. Booleans and numbers are
kept, since `false` and `0` are values. This applies wherever a task is printed: `show`, `next`,
`brief`, `tree`, `mine`, and the rows of `list --full-rows` (below). The audit log (`tp log`) is
not a task object and is unchanged.

One function turns a task into its lean object, beside `commands/args.py:task_data`. No command
drops fields by hand.

## Acknowledgements

Without `--full`, a command that changes a task writes an acknowledgement, not the task:

```json
{"ok": true, "data": {"id": "T-0012", "status": "doing", "title": "Session model"}}
```

To that it adds only what the command itself produced, under the names used today: `warnings`,
`plan_commit`, `added_checkpoint`, `implied_tags`, `moved_dependents`, `dependents`, `unblocked`,
`rework`, `branch`, and so on. Nothing a caller passed in is echoed back.

- `start`, `done`, `approve`, `block`, `unblock`, `cancel`, `reopen`, `note`.
- `add` (one task: also `parent`; a bulk file: `created` as a list of acknowledgements, where it
  prints whole tasks today), `edit`, `park`, `unpark`, `focus`, `unfocus`, `ask`, `answer`,
  `decide`, `attest`.
- `verify`: the acknowledgement plus `verify: {"exit_code": 0, "seconds": 1.2}`. The output tail
  is printed only when the command fails, in the error's `details`, as today.

Tests that read a whole task from a write command either read the acknowledgement or pass
`--full`. Neither weakens what a test asserts about the store: read the task back with `tp show`.

## List rows

Without `--full`, `tp list --json` writes one row per task: `id`, `title`, `kind`, `status`,
`parent`, `priority`, and `owner` when it is `human`. `--full-rows` writes lean task objects
instead, for a caller that needs descriptions.

With no status filter `tp list` lists open tasks: `todo`, `doing` and `blocked`. `--all` lists
every status; `--status` and `--parked` work as today. This holds for the table a person sees too,
so the two modes never disagree. `--all-projects` follows the same rule.

`errors.task_not_found` stops pointing at `tp list`. Its hint names `tp status`, whose output is
bounded however large the store grows.

## One call per step

- `tp next --start` claims the task `tp next` would print, exactly as `tp start ID` would: the
  same refusals, the same preflight, and `--branch` to cut its branch. It prints the lean task,
  now `doing`. `--brief` prints what `tp brief ID` prints instead, so the refs are read in the
  same call. With nothing ready it exits 3 with today's details and changes nothing.
- `tp done` and `tp approve` add `next`: the `id` and `title` of the task `tp next` would print
  now, or `null`. When it is `null` they also add `waiting`, holding the non-empty members of the
  details `tp next` gives with exit 3 (`doing`, `blocked`, `awaiting_approval`, `needs_decision`,
  `human_owned`, `waiting_on_projects`), `{}` when nothing is left. Naming the next task never
  fails the close: where `tp next` would refuse, as on an unreconciled plan, `waiting` holds
  `refused`, the error it would give. `--full` adds neither. An agent never needs `tp status`
  between tasks.

The loop the skill teaches becomes: `tp next --start --brief`, work, `tp verify ID` until it
passes, commit, `tp done ID`. It never claims a task a second time: resuming a `doing` task after
a restart still starts from the session brief, which names it.

## Output budget

`tests/test_output_budget.py` keeps the saving from eroding. It builds a store with a milestone
and tasks of realistic size (a description, three acceptance criteria, two refs, two notes) and
asserts, on stdout characters in JSON mode:

- the lean loop (`next --start`, `note`, `verify`, `done`) is at most 40% of the same loop run
  with `--full`;
- `tp list` over 100 tasks, 20 of them open, is at most 4,000 characters;
- no acknowledgement holds a `description`, `acceptance` or `notes` member.

The task that adds it also measures this repository's own store before and after, and records the
two figures in a note: no values from another project's store.

## Skill layout

The skill becomes a directory, shipped in the wheel under `taskplan/assets/skill/`:

```text
SKILL.md                 the core: at most 6,000 characters
reference/planning.md    verify commands, acceptance, refs, breaking a spec into tasks, splitting
reference/owner.md       a person's task, checkpoints in detail, questions, decisions
reference/reconcile.md   reconciling the plan, parked work
reference/gates.md       protected paths, sign-offs, fix rounds, skipping verify
reference/projects.md    other projects, waits
reference/git.md         branches, plan commits, merging plans, renumbering
reference/commands.md    the table of useful commands
```

The core holds what every session needs: the loop above, the exit codes, the rules that are never
to be broken (a checkpoint is a person's; never `--force` past a refusal; never edit
`.plan/config.toml` or `.plan/*.jsonl`; never weaken a verify or a criterion), block or retry, and
an index saying which reference to read when. Every rule in today's skill lands in exactly one
file; none is dropped.

Installing (`claude_setup.py`, `skill_scope.py`) writes the whole tree, in the project or the user
scope. `--refresh` and `--force` replace it and remove files under `skills/taskplan/` that this
`tp` no longer ships; nothing outside that directory is touched. `skill_is_stale` compares every
file. Removing the project copy removes the directory.

Guidance arrives when it is needed: an error whose fix is described in a reference names the file
in its hint, such as `E_UNRECONCILED` naming `reference/reconcile.md`. The instructions snippet
and the loop script's prompt teach the new loop. `tests/test_skill_budget.py` holds the core to
its size and checks every file the core's index names is shipped.

## Repository ids

Ids are allocated per clone, not per checkout. The high-water mark of each prefix lives in the
git common directory, which every worktree and branch of a clone shares:
`<git-common-dir>/taskplan/ids.json`, written under a file lock beside it.

- A new id is one more than the larger of the store's highest id and the mark; the mark is then
  written. A bulk file reserves its whole block under one lock. Marks are kept per store path, so
  two stores in one clone do not share numbers. An id handed to a write that then fails is
  skipped, never reused, and a git directory that cannot be written fails the command rather than
  falling back to numbering that another worktree may repeat.
- The first time, with no file, the mark is seeded from every local branch tip's
  `.plan/tasks.jsonl` and every worktree's copy on disk, best effort: what cannot be read is
  logged and skipped.
- Outside a git repository, ids are allocated as today.
- The git runner and the paths are parameters, as elsewhere (`gitops.Runner`).

Two clones on two hosts can still both create `T-0092`. That is detected at merge, below.

## Merging plans

`tp merge-file tasks|events BASE OURS THEIRS` is a git merge driver: it writes the result to
`OURS` and exits 0, or exits 1 and leaves `OURS` alone.

- **Events**: the union of both sides' lines, without duplicates, ordered by timestamp and stable
  within one. It never conflicts.
- **Tasks**, by id, field by field against the base. Changed on one side: that side's value.
  Changed alike on both: that value. A list both sides added to (`notes`, `questions`, `files`,
  `tags`, `refs`, `acceptance`, `depends_on`, `docs`, `attestations`, `allow_paths`, `waits_on`,
  `replaced_by`): the base's items both sides kept, then ours, then theirs, without duplicates. An
  item either side removed stays removed. Two questions asked under one number are renumbered
  apart. Any other field changed differently on both sides: the side whose `updated_at` is later
  wins (a tie keeps ours), and a note on the task records the other value and that a merge chose.
  No change is lost without a trace. The merge works on the raw JSON, so a field this `tp` does
  not know is merged too. A combination that fails validation exits 1: the driver never guesses.
- **The same id added on both sides with different content** is a collision, not a conflict. The
  driver exits 1 and names the ids and the fix: `tp renumber ID` on the incoming branch.

`tp renumber ID` gives a task the next free id and rewrites every reference to it in the store:
other tasks' `parent`, `depends_on` and `replaced_by`, a parked task's origin, the docs that link
it, its local verify output file, and its own events. Before it allocates, it raises the clone's
mark past the ids on every local and remote-tracking branch, so it skips ids another clone has
used. It records the old id in a note. Commit trailers already written keep the old id; the note
is how a reader connects them. A `waits_on` in another project that names the task is not
rewritten; that project changes it.

The merged store is checked like any other: `tp check` after a merge reports a dangling
dependency or a cycle the two sides made together.

Installing: `tp init` adds two lines to `.gitattributes` and sets the driver in the clone's git
configuration, which git does not version:

```text
.plan/tasks.jsonl  merge=tp-tasks
.plan/events.jsonl merge=tp-events
```

A clone whose `.gitattributes` names the drivers but whose configuration lacks them falls back to
git's text merge, as today. The session brief and `tp check` (`merge-driver-missing`, a warning)
say so and name `tp init`. An end-to-end test merges two branches of a temporary repository
(`tests/gitrepo.py`), each with new tasks, notes and a closed task.

## Folding the plan commit

`tp done ID --fold-plan` closes the task and amends the work commit to carry `.plan/`, so a task
is one commit. It checks before running verify, and refuses with `E_USAGE` and the reason unless:

- HEAD's message carries the task's trailer;
- HEAD is on no remote-tracking ref and not reachable from `main_ref`, so no published commit is
  rewritten;
- nothing is staged.

It refuses too outside a git repository, when git ignores `.plan/`, and for a milestone or a
checkpoint.

It cannot be combined with `--commit`, `--commit-head` or `--commit-plan`. The task's `commit` is
left empty, since a commit cannot hold its own id; the trailer finds it, as after a squash merge
(`commits.CommitIndex`). If the amend fails, a hook for instance, the task stays done, `.plan/`
stays staged, and the command warns `plan-uncommitted`. Milestones and checkpoints have no work
commit and keep `--commit-plan`.

## Small fixes

- **`tp verify` on a closed task writes nothing.** For a `done` or `cancelled` task it runs the
  command, reports the result with `"recorded": false`, and leaves both files untouched. An open
  task records `last_verify` as today.
- **An empty variable is unset.** A `TP_*` variable set to the empty string is treated as absent,
  for every setting. `TP_PROJECT=` with `--root` no longer fails.

## Rollout

0.10.0 changes the JSON an agent reads, so the skill and the tool must change together.

- An agent learns the output from the skill, which is refreshed with the tool.
- `scripts/tp-loop.sh` reads only an exit code and is unaffected.
- A script that reads a task's fields from a write command passes `--full`, or reads `tp show`.
- Each clone needs `tp init` once for the merge driver. A clone without it merges as it does
  today.

The owner reviews the branch at a checkpoint before it merges. After the merge they reinstall the
tool and refresh each project; that task is theirs, and its steps are checked against the commands
as built.

## Building it in parallel

Until the merge driver exists, one session writes the plan. The orchestrating session runs every
`tp` write on `feat/agent-efficiency`. Each worker gets one task, its brief and its trailer line,
works in its own worktree cut from that branch, changes code and tests only, runs the task's
verify and the gate, and commits. It runs no `tp` command that writes. The orchestrator merges
each worker's branch, runs the full suite, then closes the task.

| Wave | Tasks, by key | Files they own |
|---|---|---|
| 1 | `lean-core`, `skill-tree`, `repo-ids`, `merge-file`, `empty-env` | `output.py`, `commands/args.py`; `claude_setup.py`, `skill_scope.py`; `store.py`; new modules; `config.py` |
| 2 | `ack-state`, `ack-edit`, `list-rows`, `renumber`, `merge-install` | `commands/state.py`, `start.py`; the other write commands; `commands/query.py`; new modules; `commands/init.py` |
| 3 | `one-call`, `verify-readonly` | `commands/query.py`, `state.py`, `start.py`; `gate.py` |
| 4 | `fold-plan`, `budget` | `gitops.py`, `commands/state.py`; tests only |
| 5 | `skill-core`, then `readme`, then `release` | `assets/`; `README.md`; `pyproject.toml` |

Where two tasks of a wave touch one file (`cli.py` to register a command, `config.py` for a
setting, a shared test file), the orchestrator resolves the merge.

## Left to the builder

Module layout and names; exact wording of hints and warnings; which of the new behaviours earn an
entry in `features.KNOWN`; tests following the existing suites.
