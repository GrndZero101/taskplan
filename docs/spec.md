# plan-cli — Agent Task & Plan Tracker: Implementation Spec

Nov 21, 2026 · @owner

## 1. Overview & goals

Build `tp`, a small Python CLI that Claude Code uses as its persistent task and plan store
during long unattended runs. State lives in the repo, so it survives context compaction, `/clear`
and fresh sessions. Every task can carry a verify command, and `tp done` refuses to close a task
until that command passes.

### Goals

1. One source of truth for tasks, milestones and plan/spec documents, versioned with git.
2. Agent-first interface: few commands, deterministic `--json` output, no interactive prompts.
3. A deterministic completion gate: `done` runs the task's verify command.
4. Markdown export of the board, individual tasks, and plan/spec documents for humans and for
   re-priming fresh sessions.
5. Drop-in Claude Code integration: CLAUDE.md snippet, skill, permission allowlist, Stop hook,
   outer-loop script.

**Non-goals:** multi-user sync, a web UI, a database server, or integration with
Jira/Linear/GitHub Issues (see section 9).

## 2. Scaffold & stack

Generate the project from
[python-template-cli-typer](https://github.com/GrndZero101/python-template-cli-typer) with
copier, then build on its existing conventions rather than replacing them.

```bash
copier copy gh:GrndZero101/python-template-cli-typer taskplan
# project name: taskplan · package: taskplan · console script: tp
# python: 3.12 · licence: MIT · CI: github
```

| Concern | Choice |
| --- | --- |
| CLI | typer (from template); one module per command group |
| Models & validation | pydantic v2 models for Task, Doc, Event |
| Config | pydantic-settings (template): flag → env `TP_*` → `.plan/config.toml` → default |
| Human output | rich tables, only when stdout is a TTY and `--json` is not set |
| Logging | loguru to stderr only; stdout is reserved for command output |
| Env & gate | uv, prek, ruff, ty, rumdl (template base layer) |
| Tests | pytest + typer `CliRunner`; tmp-dir fixtures per test |
| Runtime deps | Nothing beyond the template's set plus `filelock` (and `tomli-w` if writing config) |

### Package layout

```text
src/taskplan/
  cli.py            # typer app, global options (--json, --root)
  commands/         # init, task, doc, export, import_, check
  models.py         # Task, Doc, Event, enums
  store.py          # load/save JSONL, locking, id allocation
  verify.py         # run verify commands, capture results
  render/markdown.py# all markdown export
  render/table.py   # rich output
  errors.py         # error codes -> exit codes
```

## 3. Data model & storage

All state lives under `.plan/` at the repo root and is committed to git. Files are plain text so
diffs stay reviewable.

```text
.plan/
  config.toml      # project settings (default verify timeout, id prefix, export path)
  tasks.jsonl      # one Task per line, sorted by id, rewritten atomically
  events.jsonl     # append-only audit log
  docs/            # plans/specs as markdown with YAML frontmatter
    D-0001-auth-spec.md
  .lock            # filelock; gitignored
  .verify/         # verify output tails with verify_output = "local"; gitignored (0.2.0)
```

### Task

| Field | Type | Notes |
| --- | --- | --- |
| `id` | str | `T-0001`, monotonic, never reused; from 0.10.0 allocated per clone, from a mark in the git common directory ([spec-agent-efficiency.md](spec-agent-efficiency.md#repository-ids)) |
| `title` | str | required, one line |
| `kind` | enum | `milestone` \| `task` \| `bug` \| `chore` \| `checkpoint` |
| `status` | enum | `todo` \| `doing` \| `blocked` \| `done` \| `cancelled` |
| `parent` | str? | milestone id for sub-tasks; one level of nesting only |
| `depends_on` | list\[str\] | task ids that must be `done` before this is ready |
| `priority` | int | 0 (highest) to 3; default 2 |
| `description` | str | markdown |
| `acceptance` | list\[str\] | acceptance criteria, each a checkable statement |
| `verify` | str? | shell command; exit 0 = pass |
| `docs` | list\[str\] | linked doc ids, e.g. `D-0001` |
| `refs` | list\[str\] | repository files to read, `docs/04-design.md#fifo`; `/` separators (0.2.0) |
| `files` | list\[str\] | paths touched, appended by the agent |
| `notes` | list\[Note\] | `{ts, text}` progress notes, append-only |
| `blocked_reason` | str? | required when status is `blocked` |
| `commit` | str? | SHA recorded on `done` |
| `branch` | str? | branch checked out at `done`, inside a git repository (0.2.0) |
| `last_verify` | VerifyResult? | `{ts, exit_code, duration_s, output_tail}`; with `verify_output` set, also `output_file` or `output_dropped` (0.2.0) |
| `tags` | list\[str\] | free-form |
| `meta` | dict\[str, Any\] | arbitrary extra metadata |
| `created_at` / `updated_at` / `started_at` / `done_at` | datetime | UTC ISO-8601 |
| `approval` | Approval? | `{ts, actor, git_user, note}`, set by `tp approve` on a checkpoint (0.2.0) |
| `attestations` | list\[Attestation\] | `{ts, actor, role, result, note, head}` sign-offs by `tp attest`; the latest per role counts (0.3.0) |
| `rounds` | int | times `tp done` was refused by a failing verify or a failed sign-off; absent while 0 (0.3.0) |
| `questions` | list\[Question\] | `{n, ts, actor, text, answer, answered_at, answered_by}`, from `tp ask` / `tp answer` (0.3.0) |
| `needs_decision` | bool | blocked until its open questions are answered; registers the store feature `needs-decision` (0.3.0) |
| `allow_paths` | list\[str\] | globs of protected paths the task may change; added only at a terminal (0.3.0) |

Fields added after 0.1.0 are omitted from `tasks.jsonl` while empty, so a store that uses no newer
feature is byte-compatible with 0.1.0. A store holding a checkpoint needs 0.2.0 or later.

**Status transitions** (anything else is rejected with `E_TRANSITION`):

- `todo` → `doing`, `blocked`, `cancelled`
- `doing` → `done` (verify gate), `blocked`, `todo`
- `blocked` → `todo`, `doing`, `cancelled`
- `done` → `todo` only via `tp reopen`

A task is **ready** when it is `todo`, every `depends_on` is `done`, and it is not a milestone
with open children. A milestone auto-completes only through `tp done`, which also requires all
children `done` or `cancelled`.

### Checkpoints (0.2.0)

A `checkpoint` (ids `C-0001`, setting `checkpoint_prefix`) is a task only a person closes. It is
never ready, so `tp next` never returns it; it is never started; `tp done` refuses it with
`E_TRANSITION`. It moves `todo` → `done` only through `tp approve ID [--note TEXT]`, which runs
its verify command first, if it has one, as a precondition, and records `approval`. A checkpoint
whose own dependencies are done is *awaiting approval*: `tp status` reports it in
`awaiting_approval`, and `tp next` with nothing else ready exits 3 naming it in `details`.

`tp approve`, and `tp reopen`, `tp cancel` and `tp edit --rm-dep` of a checkpoint, refuse with
`E_USAGE` unless stdin is a terminal (`approve_requires_tty`, default `true`). With the deny rules
`tp init --claude` writes, this keeps an agent from drifting past a checkpoint. It is not
authentication: a process that opens a terminal can still approve.

**Checkpoints after sensitive work (0.3.0).** `checkpoint_after_tags = [...]`: `tp check`
reports `missing-checkpoint` for a milestone with a child carrying such a tag and no checkpoint
depending on the milestone, and for such a task outside any milestone with no checkpoint depending
on it; `tp add --from-file` reports them as warnings and exits 0. When `tp done` adds such a tag
through the path rules and the task's milestone (or the task) has no checkpoint after it:
with `auto_checkpoint = true` it adds, in the same transaction, a checkpoint `"Review <title>: work
tagged <tag>"` depending on it, makes every open task or milestone depending on it also depend on
the new checkpoint, and names it in `added_checkpoint`; otherwise the output gains a
`missing-checkpoint` warning.

A ref (0.2.0) is a path relative to the repository root with an optional `#anchor`. `tp check`
reports a ref to a missing file, a path outside the repository, and an anchor into a markdown file
that no heading produces under GitHub's slug rules (lower case, punctuation dropped, spaces to
hyphens, repeats numbered `-1`, `-2`) and no `id`/`name` attribute names.

### Path rules (0.3.0)

`[[path_rules]]` in `config.toml`, each `{glob, action, tag?}`: `protect` or `tag`. A task's
changes are the files differing between `git merge-base <main_ref> HEAD` and the working tree,
plus untracked files not ignored, minus `.plan/` (`changes.task_changes`, through the injectable
runner). On `main_ref` itself the list is empty. Globs are repo-relative with `/`, `**` crosses
directories, matched by `PurePath.full_match`.

`tp done` of a task, bug or chore applies them before the verify command: a changed file matching
`protect`, not covered by the task's `allow_paths`, refuses with `E_PROTECTED_PATH` listing
`{path, globs}`; each matched `tag` rule adds its tag, reported in `implied_tags`. Outside git the
JSON says `path_rules: "skipped: not a git repository"`; with no rules no git call is made; an
unresolvable `main_ref` is `E_GIT`. `tp changes ID [--json]` lists the files and the rules each
matches. `tp check` reports `path-rule-action` and `path-rule-tag`. Adding `allow_paths`
(`--allow-path` on `tp add` and `tp edit`, `allow_paths` in a bulk file) needs a terminal, as
`tp approve` does; `--rm-allow-path` does not.

### Sign-offs (0.3.0)

`[[signoff_rules]]` `{tag, roles}` in `config.toml`. `tp attest ID --role R --result pass|fail
[--note T]` appends an attestation to a doing task, with `head` = HEAD's commit; its actor may not
be the actor of the task's latest `start` event (`E_SIGNOFF_ACTOR`). On `tp done` of a task, bug or
chore, after the path rules, each role required by the task's tags plus the implied ones needs a
latest attestation that passed and is current (no file outside `.plan/` differs between `head` and
the working tree); otherwise `E_SIGNOFF_MISSING`, exit 1, `details.roles: [{role, state}]` with
`missing`, `failed` or `stale`, and the implied tags are recorded. `tp show --blind` omits
attestations. `tp status` gains `awaiting_signoff`: doing tasks whose verify passed or never ran and
that lack a passing sign-off, staleness not checked.

### Fix rounds (0.3.0)

`rounds` grows by one on each `tp done` refused by a failing verify (exit 2) or a `failed`
sign-off, never on `tp verify`, a missing or stale sign-off, or a usage error. With `max_rounds = N`
(0 is off) the refusal that brings it to N also blocks the task, reason `"failed N rounds"`, in the
same transaction, and `details.blocked` is `true`. `tp unblock` keeps the count; `tp unblock ID
--reset-rounds` sets it to 0 and needs a terminal; `tp reopen` sets it to 0.

### Questions and decisions (0.3.0)

`tp ask ID TEXT` appends a question numbered from 1 per task and leaves the status alone.
`tp answer ID N TEXT` records the answer (no terminal rule; an unknown N is `E_NOT_FOUND`).
`tp block ID --needs-decision --reason TEXT` needs an open question (else `E_USAGE`, hint naming
`tp ask`), blocks, and sets `needs_decision`; `tp unblock` of it refuses with `E_OPEN_QUESTIONS`
while one is open, and clears the flag; `tp cancel` clears it too. `tp questions [--open]` lists
them. `tp status` gains `needs_decision: [ids]` and `open_questions: N`; the SessionStart brief
lists "Needs a decision"; `tp next` exiting 3 adds `details.needs_decision`; the Stop hook allows
the stop and names them in `systemMessage`.

### Brief (0.3.0)

`tp brief ID [--blind] [--max-chars N] [--with-parent] [--json]` prints the task (`tp show`, or
the blind view), then per ref: a markdown file with an anchor gives the section from its heading to
the next heading of the same or higher level (fenced headings ignored; an HTML `id` anchor runs to
the next heading); without an anchor, the whole file; any other file or a directory goes under
`also_read`. Then each linked tp doc's body and each done dependency with `merged_in`.
`--with-parent` adds the milestone's refs. Included texts are capped at `--max-chars` (setting
`brief_max_chars`, default 40000): the longest is cut first at a line boundary, replaced by
`[cut: N characters; read PATH#anchor]`, deterministically. Unfollowable refs are `problems`, and
the exit is still 0. JSON: `{task, sections: [{ref, path, anchor, heading, text, cut_chars}],
docs, also_read, dependencies, problems}`.

### Doc (plans, specs, ADRs)

Docs are markdown files in `.plan/docs/`, named `<id>-<slug>.md`, with YAML frontmatter: `id`,
`title`, `kind` (`spec` | `plan` | `adr` | `note`), `status` (`draft` | `approved` |
`superseded`), `tasks` (linked ids), `created_at`, `updated_at`. The body is free markdown, so
Claude and humans can edit it directly.

### Event

Every mutation appends `{ts, actor, action, target, before, after}` to `events.jsonl`. `actor`
comes from `TP_ACTOR` (default `agent`). This is the audit trail for unattended runs. While a run
is open (0.3.0) every event also carries `run`; outside one the key is absent.

### Stats (0.3.0)

`tp stats [--by tag|kind|parent|actor|meta:KEY] [--since DATE] [--run ID] [--json]`: for each group
of done tasks, `closed`, `timed`, `median_s` and `total_s` from `started_at` to `done_at`,
`rounds_median`, `rounds_total`, `failed_signoffs`, `skipped_verifies`, and `meta: {KEY: {total,
counted, ignored}}` for each of `stats_meta_keys`, summing values that parse as decimals. `--by
actor` uses the actor of each task's latest `done` event; `--run` keeps tasks whose `done` event
carried that run; without `--by` there is one group, `all`.

### Runs (0.3.0)

`tp run start [--label T]` opens `R-0001` (setting `run_prefix`) in `.plan/runs.jsonl`,
`{id, label, started_at, ended_at, actor, end_reason}`, refusing a second open run with
`E_RUN_OPEN`; `tp run end [--reason T]` closes it. `tp run show ID [--json]` reports from the
run's events: `started`, `closed` (with `merged_in`), `rounds`, `signoffs`, `questions`,
`needs_decision`, `checkpoints_added`, `skipped_verifies`, and `waiting` now
(`awaiting_approval`, `needs_decision`, `blocked`). `tp export run ID [-o PATH]` renders it as
deterministic markdown. `tp run list` lists runs. A store with no runs has no `runs.jsonl`.

### Storage rules

- Writes take the file lock, write to a temp file, then `os.replace` (atomic).
- `tasks.jsonl` is sorted by id with stable key order, one compact JSON object per line.
- Unknown fields from a newer version are preserved on round-trip
  (`model_config = extra="allow"`).
- `.plan/` is found by walking up from the cwd, overridable with `--root` / `TP_ROOT`.

### Store features and the version floor (0.3.0)

- An unknown setting in `config.toml` is always refused, by every command, so a feature switched
  on by a setting is safe from older versions. The error says the setting may come from a newer
  `tp` and how to upgrade.
- A feature switched on by data that an older `tp` would mishandle is *registered*. While any
  task uses it, its name is in `features = [...]` in `config.toml`, written before the data on
  each write; once nothing uses it, the name, and the key when empty, is removed. Only that line
  is edited. A `tp` that does not know a listed name refuses every write with `E_STORE_FEATURE`
  (exit 1); `status`, `list`, `show`, `next`, `brief`, `changes`, `check`, `log`, `export`,
  `questions`, `stats`, `run show` and `features` still read, with a warning on stderr. The only
  registered feature in 0.3.0 is `needs-decision`. 0.2.0's features are the baseline and are
  never registered. Later versions register `waits-on`, `owner`, `parked` and `decisions`;
  0.10.0 registers none, and 0.11.0 registers `status-since`, which every store it writes uses.
- `min_tp_version = "X.Y.Z"`, set by the project, makes an older `tp` refuse writes the same way
  with `E_TP_TOO_OLD`.
- `tp features [--json]` lists each feature introduced after 0.2.0: `name`, `introduced`,
  `switch` (`setting` or `data`), `settings`, `registered`, `used`. `tp check` reports
  `features-drift` when the line differs from the data.

## 4. CLI commands

Every command accepts the global options `--json`, `--root PATH` and `--quiet`. Commands never
prompt; missing required input is an error.

### Tasks

| Command | Purpose |
| --- | --- |
| `tp init [--prefix T]` | Create `.plan/` with config and empty files; idempotent |
| `tp add TITLE [--kind] [--parent] [--dep ID]... [--priority N] [--verify CMD] [--accept TEXT]... [--doc ID]... [--ref PATH]... [--tag T]... [--meta k=v]... [--desc TEXT \| --desc-file PATH]` | Create a task; prints its id |
| `tp add --from-file tasks.yaml` | Bulk-create from YAML/JSON (supports symbolic deps between new tasks) |
| `tp next [--parent ID] [--start [--branch] [--brief]]` | Return the single highest-priority ready task (priority, then a focused milestone's work, then id); exit 3 if none. `--start` (0.10.0) claims it as `tp start` would |
| `tp start ID [--branch]` | `todo`/`blocked` → `doing`; sets `started_at`; `--branch` (0.3.0) cuts its branch |
| `tp preflight` | Preconditions: a clean tree, not on `main_ref`, the project's commands (0.3.0) |
| `tp done ID [--commit SHA \| --commit-head] [--skip-verify --reason TEXT]` | Run verify gate (section 5), then → `done`; `--fold-plan` (0.10.0) amends `.plan/` into the work commit |
| `tp approve ID [--note TEXT]` | Close a checkpoint; a person at a terminal only |
| `tp block ID --reason TEXT [--needs-decision]` | → `blocked`; `--needs-decision` (0.3.0) waits for answers |
| `tp ask ID TEXT` / `tp answer ID N TEXT` / `tp questions [--open]` | Questions for the owner (0.3.0) |
| `tp unblock ID [--reset-rounds]` | `blocked` → `todo`; `--reset-rounds` (0.3.0) zeroes `rounds`, at a terminal only |
| `tp cancel ID --reason TEXT` | → `cancelled` |
| `tp reopen ID --reason TEXT` | `done` → `todo` |
| `tp note ID TEXT` | Append a timestamped note |
| `tp edit ID [--title] [--priority] [--verify] [--add-dep] [--rm-dep] [--add-accept] [--rm-accept] [--add-file]... [--add-ref] [--rm-ref] [--meta k=v] [--tag]` | Update fields |
| `tp show ID [--blind]` | Full task with notes, deps and last verify (in JSON, from 0.10.0, without its null and empty fields unless `--full`); `merged_in` inside a git repository. `--blind` (0.2.0): only id, title, description, acceptance, verify, refs and linked docs, for a verifier who must not see the builder's reasoning |
| `tp list [--status S]... [--all] [--kind] [--parent] [--tag] [--ready] [--limit N] [--full-rows]` | Filtered list. From 0.10.0, open tasks only (`todo`, `doing`, `blocked`) unless `--status` or `--all` says otherwise, and in JSON one row per task (`id`, `title`, `kind`, `status`, `parent`, `priority`, `owner` when `human`); `--full-rows` for task objects |
| `tp status` | Progress, then summary counts by status, current `doing` task, ready count, blocked list, `awaiting_approval`; progress is [spec-progress.md](spec-progress.md) |
| `tp verify ID` | Run the verify command without changing status; from 0.10.0, on a done or cancelled task, write nothing (`"recorded": false`) |
| `tp check [--commits]` | Validate store: dangling deps, cycles, schema errors, refs that do not resolve; exit 1 on problems. `--commits` also reports a done task with no commit found on `main_ref` |
| `tp trailer ID...` | Print commit-message trailers, `Task: ID`, one per line |
| `tp log [--task ID] [--since TS]` | Show events |
| `tp attest ID --role R --result pass\|fail [--note T]` | Record a sign-off (0.3.0) |
| `tp brief ID [--blind] [--max-chars N] [--with-parent]` | Task plus the doc sections it names (0.3.0) |
| `tp changes ID` | Changed files of the task's branch and the path rules they match (0.3.0) |
| `tp features` | Features this `tp` knows, and whether the store uses each (0.3.0) |
| `tp renumber ID` | Give a task the next free id and rewrite every reference to it (0.10.0) |
| `tp merge-file tasks\|events BASE OURS THEIRS` | Git's merge driver for the two plan files, installed by `tp init` (0.10.0) |

### Docs

| Command | Purpose |
| --- | --- |
| `tp doc new TITLE --kind spec\|plan\|adr\|note [--from-file PATH]` | Create a doc; prints id and path |
| `tp doc list [--kind] [--status]` | List docs |
| `tp doc show ID` | Print frontmatter + body |
| `tp doc link DOC_ID TASK_ID...` | Link a doc and tasks both ways |
| `tp doc status ID draft\|approved\|superseded` | Change doc status |

### JSON output contract

- `--json` prints exactly one JSON object to stdout: `{"ok": true, "data": ...}` (plus `target` for
  a command aimed at another project, 0.4.0; see [spec-projects.md](spec-projects.md)) or
  `{"ok": false, "error": {"code": "E_...", "message": "...", "details": {...}}}`.
- Task objects use the model's field names; datetimes are ISO-8601 UTC.
- `TP_JSON=1` makes `--json` the default, which the Claude Code integration sets.
- From 0.10.0 what is inside `data` is leaner: task objects leave out null and empty fields, a
  command that changes a task prints an acknowledgement (`id`, `status`, `title` and what the
  command produced) in place of the task, `tp list` prints rows, and `tp done` and `tp approve`
  name the next task. The global `--full` (`TP_FULL=1`) brings back the objects this section
  describes. [spec-agent-efficiency.md](spec-agent-efficiency.md) is the design and says what
  changed; the README's "Output and exit codes" describes the output as built.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Validation or usage error |
| 2 | Verify gate failed |
| 3 | Nothing to return (`next` with no ready task, `list` empty with `--fail-empty`) |
| 4 | Not found |
| 5 | Store locked or corrupt |

0.3.0 adds, all exit 1: `E_STORE_FEATURE`, `E_TP_TOO_OLD`, `E_PROTECTED_PATH`,
`E_SIGNOFF_MISSING`, `E_SIGNOFF_ACTOR`, `E_OPEN_QUESTIONS`, `E_PREFLIGHT`, `E_RUN_OPEN` and `E_GIT`.

## 5. Verify gate

`tp done` only closes a task when its verify command exits 0. This is the tool's core feature:
it turns "looks done" into a pass/fail signal the agent cannot talk its way past.

1. Task must be `doing` (or `todo` with `--force-start`), and every `depends_on` must be `done`.
2. Milestones additionally require every child to be `done` or `cancelled`.
3. If `verify` is set, run it with `bash -c` from the repo root, with env `TP_TASK_ID` set, and a
   timeout (default 600 s, `--timeout` or config).
4. Record `last_verify` with exit code, duration and the last 4,000 characters of combined
   output, whatever the result. Setting `verify_output` (0.2.0) keeps the output out of the
   committed store: `local` writes it to the gitignored `.plan/.verify/<ID>.txt` and records
   `output_file`, `none` keeps it nowhere and records `output_dropped`; in both, `output_tail` is
   empty and events redact any tail they would copy. `tp scrub-output` blanks tails already
   stored, one event per task; `events.jsonl` history cannot be rewritten.
5. Exit 0 → status `done`, set `done_at`, record `--commit` / `--commit-head` SHA, append event.
   Non-zero or timeout → status unchanged, exit code 2, error `E_VERIFY_FAILED` with the output
   tail in `details`, in every `verify_output` mode.
6. No `verify` set: allowed only if config `require_verify = false` (default `true` for `task`
   and `milestone`, `false` for `chore`). Otherwise `E_NO_VERIFY`.
7. `--skip-verify --reason TEXT` bypasses the gate, records the reason, and tags the task
   `verify-skipped`. Disable entirely with config `allow_skip_verify = false` for unattended
   runs.

### Branch, plan commit and preflight (0.3.0)

- `tp start ID --branch`: refuses unless the tree is clean outside `.plan/` (`E_PREFLIGHT`), then
  creates and switches to `branch_template` (default `task/{id}-{slug}`; slug: lower case, words
  joined by `-`, at most 40 characters, cut at a word boundary) and starts the task. An existing
  branch is `E_CONFLICT`. From 0.3.2, `{type}` in a template is the task's `meta.type` if set,
  else `fix` for a bug, `chore` for a chore or checkpoint, and `feat` for anything else.
- `--commit-plan` on `tp done` and `tp approve`: after the store change, `git add -A -- .plan` and
  `git commit -m <plan_commit_template + trailer> -- .plan`, hooks running as usual. A failure
  leaves the store change, exits 1 with `E_GIT` and `details.git_output`. Without it, in a git
  repository, both warn `plan-uncommitted` when `git status -- .plan` lists anything; git that
  cannot answer, or no repository, gives no warning.
- `tp preflight [--json]`: checks `{name, ok, detail}` `git-repo`, `clean-tree`, `not-main` (unless
  `preflight_allow_main`), then each `preflight` command through the verify shell and timeout,
  output kept per `verify_output`. Any failure: exit 1, `E_PREFLIGHT`, `details.checks`.
- `preflight_on_start = true`: `tp start` runs the preflight first; with `--branch`, clean-tree,
  then the branch, then the rest.

### Finding the commit after a squash merge (0.2.0)

`--commit-head` records a SHA that a squash or rebase into `main` discards. The commit finishing a
task therefore carries the trailer `tp trailer ID` prints (`commit_trailer`, default `Task`), and
`tp show` and task export resolve `merged_in` from git when asked, writing nothing to the store:
a stored `commit` reachable from `main_ref` (default `main`) as is, then, for each commit on
`main_ref` whose message has the line `Task: ID`, the first-parent commit of `main_ref` that
brought it in (itself, or the merge of its branch). Two git calls build the index whatever the
number of tasks; outside a repository `merged_in` is absent.

Verify commands should be fast and specific, e.g. `uv run pytest tests/test_auth.py -q` rather
than the whole suite. The milestone's verify command should run the full gate.

## 6. Markdown export

`tp export` renders the store to markdown for humans, PR descriptions, and re-priming a fresh
Claude session. Export is read-only: the JSONL store stays the source of truth.

| Command | Output |
| --- | --- |
| `tp export board [-o PATH]` | Todo board: progress summary, then tasks grouped by milestone, as `- [ ]` / `- [x]` checklists |
| `tp export task ID [-o PATH] [--blind]` | One task in full: fields, acceptance criteria as checkboxes, verify command, notes, last verify result, linked docs; `--blind` as `tp show --blind` |
| `tp export doc ID [-o PATH] [--with-tasks]` | A plan/spec doc, optionally with its linked tasks' live status appended |
| `tp export plan [-o PATH]` | Combined plan: all `approved` docs + the board + open blockers, in one file |
| `tp export all --dir PATH` | Board, every task and every doc as separate files, plus an `index.md` linking them |
| `tp export run ID [-o PATH]` | A run's review page (0.3.0) |

Default output is stdout; `-o` writes a file. `tp export plan -o PLAN.md` is the canonical way to
regenerate PLAN.md.

**Options shared by all export commands:**

- `--status S` to filter (e.g. hide `done` and `cancelled`).
- `--include-notes` / `--no-notes` (default: last 3 notes per task).
- `--include-meta` to render the `meta` dict as a table.
- `--template PATH` for a Jinja2 template override (optional extra `taskplan[templates]`).

### Board format (example)

```markdown
# Plan board — taskplan
_Exported 2026-11-21 05:00 UTC · 12 tasks · 7 done · 1 doing · 1 blocked_

## M-0001 Auth (3/5)
- [x] T-0002 Session model — done 2026-11-20, a1b2c3d
- [ ] T-0003 OAuth callback — **doing** · verify: `uv run pytest tests/test_oauth.py`
- [ ] T-0004 Token refresh — blocked: waiting on T-0003

## Blockers
- T-0004: waiting on T-0003
```

**Rules:** output is deterministic (stable ordering, no timestamps other than the header), so
re-exporting an unchanged store produces no git diff. The header timestamp is omitted with
`--no-timestamp`.

**Import (one-way, for bootstrapping):** `tp import markdown PLAN.md` parses `- [ ]` checklist
items under `##` headings into milestones and tasks, so an existing hand-written plan can be
migrated once. Round-tripping edits back from exports is out of scope.

## 7. Claude Code integration

`tp init --claude` writes or merges all of the following into the target repo, never overwriting
existing content without `--force`. Each piece is also documented in the README so it can be
applied by hand.

> **Superseded in part.** The snippet, the skill and the loop script below are the original
> design. From 0.10.0 the skill is a directory (`SKILL.md`, a core of at most 6,000 characters,
> and `reference/*.md`), and the snippet, the loop script's prompt and the session brief teach
> the loop `tp next --start --brief` → work → `tp verify ID` → commit with the trailer →
> `tp done ID --fold-plan`; see [spec-agent-efficiency.md](spec-agent-efficiency.md#skill-layout)
> and the README's "Claude Code integration" for what is installed now.

### CLAUDE.md snippet (appended)

```markdown
## Task tracking
This repo tracks work with `tp` (see .claude/skills/taskplan). Never keep plans only in context.
- Start of session / after compaction: `tp status`, then `tp next`.
- Work one task at a time: `tp start ID` → implement → `tp done ID --commit-head`.
- Record decisions and dead ends with `tp note ID "..."`.
- If stuck after 2 attempts: `tp block ID --reason "..."` and move to `tp next`.
- Never edit .plan/*.jsonl by hand.
```

### Skill: `.claude/skills/taskplan/SKILL.md`

Describes the full loop (status → next → start → implement → verify → done → commit), the JSON
contract, how to write good verify commands and acceptance criteria, how to break a spec doc into
tasks with `tp add --from-file`, and when to block vs. retry.

### Settings: `.claude/settings.json` (merged)

```json
{
  "env": { "TP_JSON": "1", "TP_ACTOR": "claude" },
  "permissions": {
    "allow": ["Bash(tp *)"],
    "deny": ["Bash(tp approve *)", "Bash(tp reopen *)"]
  },
  "hooks": {
    "SessionStart": [
      { "hooks": [{ "type": "command", "command": "tp hook session-start" }] }
    ],
    "Stop": [
      { "hooks": [{ "type": "command", "command": "tp hook stop" }] }
    ]
  }
}
```

### Hook subcommands (built into `tp`)

- **`tp hook session-start`**: prints a compact markdown brief (status counts, current `doing`
  task with acceptance criteria and last notes, next ready task, blockers) to stdout so it lands
  in Claude's context on startup, resume and after compaction. Hard cap 2,000 characters.
- **`tp hook stop`**: reads the hook JSON from stdin. If ready or `doing` tasks remain, it blocks
  the stop (exit 2, reason on stderr: "N tasks remain; run `tp next`"). It allows the stop when
  nothing is ready, everything left is blocked or awaiting approval (a checkpoint is never
  remaining work; the allowed stop names it in a `systemMessage`), or `stop_hook_active` is true
  and the consecutive-block count stored in `.plan/.hookstate` exceeds `max_stop_blocks`
  (default 5).
  Confirm exact Stop hook input fields and exit-code semantics against the current
  [hooks docs](https://code.claude.com/docs/en/hooks) during implementation.

### Outer loop: `scripts/tp-loop.sh` (generated)

Fresh context per task, for the most robust multi-hour runs:

```bash
#!/usr/bin/env bash
set -euo pipefail
MAX_ITER=${MAX_ITER:-50}
for i in $(seq 1 "$MAX_ITER"); do
  tp next --json >/dev/null 2>&1 || { echo "No ready tasks. Done."; break; }
  claude -p "Run 'tp status' and 'tp next'. Complete exactly that one task following the taskplan skill: start it, implement, make its verify pass, 'tp done --commit-head', then stop." \
    --permission-mode auto --output-format json >> .plan/loop.log
done
tp export plan -o PLAN.md
```

One-session alternative: run interactively with `claude --autocompact 300k` and the same
CLAUDE.md, skill and hooks; the SessionStart hook re-primes after each compaction.

### Choosing the files (0.2.0)

A project whose `CLAUDE.md` and `.claude/settings.json` belong to a template, or which has its
own Stop hook, passes `--instructions-file PATH` (the snippet goes there, between the markers),
`--settings-file PATH` (the merge goes there, typically `.claude/settings.local.json`, deny rules
included), `--no-stop-hook` and `--no-loop-script`. The choices are saved in `.plan/config.toml`
(`claude_instructions_file`, `claude_settings_file`, `claude_stop_hook`, `claude_loop_script`),
written only when they differ from the default, and used by later runs, `--refresh` and the
SessionStart staleness check.

## 8. Testing & implementation milestones

Implement in this order. Each milestone ends with the template's gate (`prek run --all-files`)
and its tests green, then a commit. Once M2 lands, track M3 onward in `tp` itself.

| # | Milestone | Done when | Verify |
| --- | --- | --- | --- |
| M1 | Scaffold & models | Project generated; Task/Doc/Event models with transition rules; unit tests for every allowed and rejected transition | `uv run pytest tests/test_models.py -q` |
| M2 | Store | init, atomic writes, locking, id allocation, unknown-field round-trip, `tp check` (cycles, dangling deps) | `uv run pytest tests/test_store.py -q` |
| M3 | Core task commands | add, add --from-file, list, show, edit, note, start, block, unblock, cancel, reopen, status, log; JSON contract and exit codes | `uv run pytest tests/test_cli_tasks.py -q` |
| M4 | next & verify gate | Ready-task selection; `done` gate incl. timeout, output tail, skip rules, milestone child check, commit capture | `uv run pytest tests/test_next.py tests/test_verify.py -q` |
| M5 | Docs | doc new/list/show/link/status; frontmatter parsing | `uv run pytest tests/test_docs.py -q` |
| M6 | Markdown export & import | All export targets; deterministic output (golden-file tests); `--status` filters; one-way import | `uv run pytest tests/test_export.py -q` |
| M7 | Claude integration | `init --claude` merge logic; `hook session-start` (2,000-char cap); `hook stop` block/allow matrix; loop script | `uv run pytest tests/test_claude.py -q` |
| M8 | End-to-end | Scripted scenario: init → bulk add with deps → next/start/done loop with a failing then passing verify → export plan; README complete | `uv run pytest -q && prek run --all-files` |

### Test requirements

- Every command has CLI tests through `CliRunner` covering `--json` output shape and exit code,
  success and at least one failure.
- Golden-file tests for every export target under `tests/golden/`.
- Concurrency test: two processes adding tasks at once produce unique ids and a valid file.
- No test touches the real repo's `.plan/`; all use `tmp_path`.
- Coverage target 90% for `store.py`, `verify.py` and `render/markdown.py`.

## 9. Open questions & out of scope

### Open questions (defaults apply if unanswered)

- [ ] Command name: `tp` clashes with anything on your machines? Default: `tp`.
- [ ] Should `done --commit-head` also create the commit (`git commit -am`) or only record HEAD?
  Default: record only.
- [ ] Worktree/parallel agents: is a shared `.plan/` across worktrees needed? Default: one store
  per worktree; merge via git. (0.10.0 keeps one store per worktree, allocates ids per clone, and
  merges `.plan/` with a git merge driver: [spec-agent-efficiency.md](spec-agent-efficiency.md).)
- [ ] Expose `tp` as an MCP server as well as a CLI? Default: CLI only; Bash + JSON is enough
  for Claude Code.

### Out of scope for v1

- Sync with GitHub Issues, Jira or Linear.
- Web or TUI board (a later `python-tui` skill could add one).
- Round-trip editing from markdown exports back into the store.
- Multi-level task nesting beyond milestone → task.
- Time tracking and estimates beyond the timestamps already recorded.
