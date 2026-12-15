# The store

What `.plan/` holds, the features a store can turn on, and how work is parked or required to sit
under a milestone.

## The store

```text
.plan/
  config.toml      # project settings
  tasks.jsonl      # one task per line, sorted by id, rewritten atomically under a file lock
  events.jsonl     # append-only audit log: {ts, actor, action, target, before, after, run?}
  runs.jsonl       # runs, once `tp run start` has been used
  docs/            # plans, specs, ADRs and notes: markdown with YAML frontmatter
  .verify/         # verify output, with verify_output = "local"; gitignored
  .gitignore       # keeps .lock, .hookstate, loop.log and .verify/ out of git
```

Inside a git repository `tp init` also adds two lines to the repository's `.gitattributes`, and
`tp` keeps the clone's id marks in `<git-common-dir>/taskplan/ids.json`; see
[Merging plans](git.md#merging-plans).

Never edit the `.jsonl` files by hand; `tp check` reports dangling dependencies, cycles and schema
errors. Fields `tp` does not know (written by a newer version) are kept on every rewrite.

**Compatibility.** A field added after 0.1.0 is written only once a task uses it, and a setting
only once it is set, so a store using none of 0.2.0's features is written exactly as 0.1.0 wrote it
and loads in 0.1.0. A store holding a checkpoint needs 0.2.0 or later, since 0.1.0 rejects the
kind; so does a `config.toml` naming a setting 0.1.0 does not know.

Every 0.3.0 feature is off by default, and a store that uses none of them is written exactly as
0.2.0 wrote it: 0.2.0 loads it, checks it and writes to it. What a store using one needs:

| Uses | Needs | Why |
| --- | --- | --- |
| Any 0.3.0 setting: `path_rules`, `signoff_rules`, `max_rounds`, `checkpoint_after_tags`, `auto_checkpoint`, `brief_max_chars`, `branch_template`, `plan_commit_template`, `preflight*`, `run_prefix`, `stats_meta_keys`, `min_tp_version` | 0.3.0 to read or write | 0.2.0 refuses a `config.toml` naming a setting it does not know |
| A task blocked with `--needs-decision` | 0.3.0 to read or write | it registers `features = ["needs-decision"]`, which 0.2.0 refuses as an unknown setting |
| Questions, sign-offs, fix rounds, allowed paths, runs (`runs.jsonl`, and `run` on events) | 0.2.0 | 0.2.0 reads them as unknown fields and keeps them on every rewrite; it only cannot act on them, and the events it writes during a run do not carry the run's id |
| `visibility` (0.4.0) | 0.4.0 to read or write | 0.3.0 refuses a `config.toml` naming a setting it does not know |
| A task with `waits_on` (0.4.0) | 0.4.0 to write | it registers `features = ["waits-on"]`; 0.3.0 refuses writes with `E_STORE_FEATURE`, 0.2.0 refuses the key |
| `focus` on a milestone (0.5.0) | 0.2.0 | older versions keep it as an unknown field; it only orders `tp next`, so ignoring it is safe |
| `owner: "human"` (0.5.0) | 0.5.0 to write | it registers `features = ["owner"]`; 0.3.0–0.4.0 refuse writes with `E_STORE_FEATURE`, 0.2.0 refuses the key |
| `replaced_by` on a cancelled task (0.5.0) | 0.2.0 | older versions keep it as an unknown field; it is informational, and the dependencies it moved are ordinary ones |
| A `[launch]` table in the project registry (0.5.0) | 0.5.0 on that host | 0.4.0 refuses a registry holding a table it does not know; a host runs one `tp` |
| `claude_skill_scope` (0.5.1) | 0.5.1 to read or write | 0.5.0 refuses a `config.toml` naming a setting it does not know; `project`, the default, is never written |
| A `[ui]` table in the project registry (0.7.0) | 0.7.0 on that host | 0.6.0 refuses a registry holding a table it does not know; a host runs one `tp` |
| A decision: a question with options (0.9.0) | 0.9.0 to write | it registers `features = ["decisions"]`; 0.3.0–0.8.0 refuse writes with `E_STORE_FEATURE`, so none can answer a decision as plain text or close an item past a delegated one |
| Anything from 0.10.0 | 0.2.0 | 0.10.0 changes what `tp` prints, not the store: it adds no field, setting or registered feature. An older `tp` ignores the clone's id mark and numbers from the store alone, as before |
| `status_since` on tasks and docs (0.11.0) | 0.11.0 to write | every store 0.11.0 writes registers `features = ["status-since"]`, since an older `tp` would change a status and leave the date stale; 0.3.0–0.10.0 refuse writes with `E_STORE_FEATURE` |
| The merge driver in `.gitattributes` (0.10.0) | 0.10.0 on `PATH` where git merges | git runs the `tp` it finds; one without `merge-file` fails, and git reports the plan files as conflicted |

## Store features and the version floor

A store written by a newer `tp` must not be quietly mishandled by an older one, so a rule that an
older `tp` would ignore is always one it refuses:

- **Settings are strict, by contract.** Every version refuses a `config.toml` naming a setting it
  does not know, with an error saying the setting may come from a newer `tp` and how to upgrade.
  So any feature switched on by a setting is safe from older versions.
- **Rules held in data register a feature.** When `tp` first writes data that an older `tp` would
  mishandle, it adds the feature's name to a `features = [...]` line in `.plan/config.toml`, and
  removes it once no data needs it. It edits only that line; comments and every other line stay
  as they are. A store using no such feature never has the key. From 0.3.0, a `tp` that does not
  know a name in that line refuses every write with `E_STORE_FEATURE`, naming the feature; 0.2.0
  refuses the key itself as an unknown setting. In 0.3.0 the one such feature is
  `needs-decision`; 0.4.0 adds `waits-on`, 0.5.0 `owner`, 0.8.0 `parked` and 0.9.0 `decisions`.
  0.10.0 adds none. 0.11.0 adds `status-since`, which every store it writes uses: each task
  records when it entered its status, so from 0.11.0 the line is always there.
- **`min_tp_version`**, set by the project on purpose (`min_tp_version = "0.3.0"`), makes an older
  `tp` refuse every write with `E_TP_TOO_OLD`. 0.2.0 refuses the key as an unknown setting.

In both refusals the commands that only read (`status`, `list`, `show`, `next`, `check`, `log`,
`export`, `features`, and from 0.3.0 `brief`, `changes`, `questions`, `stats` and `run show`) still
work, with a warning on stderr. The fix is to upgrade: `uv tool upgrade taskplan`, or the install
command under [Installing it](install.md#installing-it). `tp features` lists every feature this `tp`
knows, the version that introduced it, whether a setting or data switches it on, and whether this
store uses it; `tp check` reports `features-drift` when the line differs from what the data uses, as
after a hand edit, and the next write corrects it.

Ids are `T-0001` for tasks, `M-0001` for milestones and `C-0001` for checkpoints (`D-0001` for
docs), monotonic and never reused. Four digits is a minimum width, not a cap: `T-9999` is
followed by `T-10000`, and ids sort numerically, so a store begun with three-digit ids carries on
from `T-012` to `T-0013`.

Inside a git repository ids are allocated per clone, not per checkout: a new id is one past the
larger of the store's highest id and a mark kept in the git common directory, which every branch
and worktree of the clone shares, so two branches of one clone never create the same `T-0092`.
The first time, the mark is seeded from every local branch and every worktree. An id handed to a
write that then fails is skipped, so a store can have gaps. Two clones on two hosts can still both
create one id; the merge finds it ([Merging plans](git.md#merging-plans)).

Statuses move `todo → doing → done`, with `blocked` and `cancelled` beside them; anything else is
`E_TRANSITION`. A task is **ready** when it is `todo`, its dependencies are done, and (for a
milestone) every child is done or cancelled. A milestone is never started: `tp done` closes it
straight from `todo` once its children are closed. A checkpoint is never ready at all; see below.

**Cancelling.** A cancelled task is final, and a task depending on one can never start: the work
was either **replaced** or **dropped**, and only a person knows which. When it was replaced,
`tp cancel T-0016 --reason "split" --replaced-by T-0051 --replaced-by T-0052` records
`replaced_by` on the cancelled task and, in the same write, moves every open dependent onto the
replacements (in place, each once, never onto itself; a replacement that depended on the old
task just drops it, so the pieces of a split stay peers), noting why; the JSON lists them in
`moved_dependents`. A replacement that is missing, cancelled or the task itself is `E_USAGE`, and
one that would close a cycle refuses the whole cancel. A plain `tp cancel` lists the open
dependents in `dependents` and warns `cancelled-dependency` for each. `tp check` gives the same
warning for any open task still depending on a cancelled one (exit 0), and `tp start`, `tp done`
and `tp approve` refusing over one name the `tp edit --rm-dep/--add-dep` fix in their hint and
list it in `details.cancelled`. `tp check` reports a `replaced_by` id that does not exist as
`dangling-replacement`.

`tp edit ID --parent M-0002` moves a task to another milestone and `--no-parent` takes it out of
one; the id and the history stay with the task. An open task cannot join a closed milestone.

## Parking work off the critical path

A task worth writing down but off the critical path, such as an idea for later or a
nice-to-have like a paperkey printout of the secret keys, is **parked**:
`tp park T-0040 --reason "after the first release"`, or `tp add "..." --park` to add it that
way. A parked task is never handed out by `tp next`, counts toward no percent done, never keeps a
milestone from closing, and is never in `tp mine`. It moves under the **Parked** milestone (the
open milestone tagged `parked`, created on first use and never closed), remembering where it came
from; `tp unpark T-0040` puts it back there, or under `--parent M-ID` or `--inbox`. Parking
is not the Inbox: the Inbox holds work still to do that has no milestone yet, while a parked task
has been looked at and set aside.

An open task never depends on a parked one. `tp park` refuses while open work depends on the
task, naming the `tp edit --rm-dep` that remaps each dependent, or parks them too with
`--with-dependents`; `tp unpark` refuses a task with parked dependencies unless
`--with-dependencies` brings them back too. `tp add --dep` and `tp edit --add-dep` refuse a
parked dependency, `tp edit --parent` refuses a parked task (unpark it instead), and `tp check`
reports `parked-dependency` and warns `duplicate-parked`. A parked task keeps the status
`todo` and carries a `parked` record (`ts`, `reason`, `from_parent`), so an older `tp`
can still read the store; the `parked` store feature keeps it from writing. Only cancelling
changes a parked task's status. `tp status` counts them, `tp list --parked` lists them, and
the tree and the TUI show the Parked milestone last.

## Requiring a milestone

`require_parent` in `.plan/config.toml` is `off` (the default), `new` or `all`. It covers tasks,
bugs, chores and checkpoints, never milestones, and ignores closed items. In `new`, `tp add` without
`--parent` (or `--inbox`), and `tp edit --no-parent`, are refused with `E_VALIDATION`;
`details.milestones` lists the open milestones. `all` adds a guard: while open orphans exist,
`tp next` and `tp start` refuse with `E_UNRECONCILED` (exit 1, `details.orphans`), `tp status`
names no next task and says to reconcile (`unreconciled` in its JSON lists the orphans), the session
brief shows "Reconcile first", and the Stop hook blocks. `--force` never gets past it.

`tp add --inbox` (any mode) files a task under the Inbox, the open milestone tagged `inbox`,
creating it if needed; a bulk file takes `inbox: true` per item. Items in the Inbox are not orphans.
`tp check` warns `orphan` (when the mode is not `off`) and `duplicate-inbox`, never failing.

`tp reconcile` prints the worksheet. When orphans exist but no milestone is open, it says the moves
file must create one (or use `inbox`) in place of an empty milestone list, and `note` in its JSON
says the same. `tp reconcile --apply FILE [--commit-plan]` applies a moves file, all or nothing,
adding a note to each moved task. A move to `parked` parks the item (reason
`parked during reconcile`), and refuses the whole file while open work depends on it that the file
does not park too; the Parked milestone itself is never a target by id. `--commit-plan` commits
`.plan/` alone as `chore(plan): reconcile orphans into milestones`. `--apply FILE --dry-run` checks
the file the same way and reports what it would create and move, with `dry_run: true`, writing
nothing:

```yaml
milestones:            # optional: new milestones
  - key: docs
    title: Documentation
    verify: uv run pytest -q && prek run --all-files
moves:                 # id -> an open milestone id, a key above, inbox, or parked
  T-0012: M-0004
  T-0013: docs
  T-0020: inbox
  T-0021: parked
```
