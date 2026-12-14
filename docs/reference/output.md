# Output, exit codes and completion

The JSON contract, what each exit code means, and shell completion.

## Output and exit codes

`--json`, `--full`, `--root PATH`, `--project NAME`, `--quiet` and `--verbose` are global and may go
anywhere on the line. An explicit `--quiet` outranks `TP_JSON` (a flag beats a variable), but not an
explicit `--json`. With `--json` (or `TP_JSON=1`) every command writes exactly one object to stdout:

```json
{"ok": true, "data": {}}
{"ok": false, "error": {"code": "E_...", "message": "...", "details": {}}}
```

The object is kept small, since an agent reads every character of it. The envelope, the error
object and the exit codes are as they were in 0.9.0; what is inside `data` is leaner, as below.
Human and `--quiet` output keep their form, except that `tp list` shows open tasks by default and
`tp done` names the next task.

**Lean task objects.** A task in that object is lean: `show`, `next`, `brief`, `tree` and `mine`
leave out each field that is null, an empty string, an empty list or an empty mapping, but always
give `id`, `title`, `kind` and `status`, and keep `false` and `0`. Only the top level is trimmed;
a note or a question inside the task keeps all its members. `tp log` prints events, not tasks, and
is unchanged.

**Acknowledgements.** A command that changes a task prints an acknowledgement, not the task: its
`id`, `status` and `title`, then only what the command itself produced, such as `warnings`,
`parent` for a new task, `n` for a new question, `branch_created`, `plan_commit`, `folded_into`,
`implied_tags`, `added_checkpoint`, `moved_dependents`, `dependents`, `unblocked` or `rework`.
Nothing the caller passed in is echoed back, and a member with no value is left out. This holds for
`add`, `edit`, `start`, `done`, `approve`, `block`, `unblock`, `cancel`, `reopen`, `note`,
`park`, `unpark`, `focus`, `unfocus`, `ask`, `answer`, `decide`, `attest` and `verify`. To read a
task, run `tp show ID`.

```json
{"ok": true, "data": {"id": "T-0012", "status": "doing", "title": "Session model"}}
{"ok": true, "data": {"id": "T-0012", "status": "doing", "title": "Session model",
  "verify": {"exit_code": 0, "seconds": 1.2}}}
{"ok": true, "data": {"created": [{"id": "T-0020", "status": "todo", "title": "Parse"},
  {"id": "T-0021", "status": "todo", "title": "Render"}], "keys": {"parse": "T-0020"}}}
```

`tp verify` adds `verify`, the exit code and the seconds it took; a failing command is still
`E_VERIFY_FAILED`, exit 2, with the output tail in the error's `details`. On a task that is `done`
or `cancelled` it runs the command and writes nothing to the store, saying so with
`"recorded": false`, so checking a closed task never dirties a clean tree; an open task records
`last_verify` as before. `tp add --from-file` prints `created`, one acknowledgement per task, and
`keys`, the id each `key` became.

**List rows.** `tp list --json` writes a row per task, not the task: `id`, `title`, `kind`,
`status`, `parent` and `priority`, and `owner` only when it is `human`. `--full-rows` writes lean
task objects instead, for a caller that needs descriptions. With no `--status`, `tp list` lists
only the open tasks, `todo`, `doing` and `blocked`, as JSON and as a table alike, and so does
`--all-projects`; `--all` lists every status, and `--status` narrows either. An id that does not
exist names `tp status` in its hint, whose output stays small however large the store grows.

**`--full`** (or `TP_FULL=1`), global like `--json`, brings back 0.9.0's objects: whole task
objects with every field, the whole task from a write command in place of its acknowledgement, and
whole tasks from `tp list` in place of rows. It does not change which tasks `tp list` picks: that
is still the open ones unless `--all` or `--status` says otherwise. It is the way out for a script
that reads a field the lean output drops; `--no-full` turns it off for one run.

**One call per step.** `tp next --start` claims the task `tp next` would print exactly as
`tp start ID` would: the same refusals with the same error codes, the same preflight, and
`--branch` to cut its branch. It prints the lean task, now `doing` (the whole task with `--full`),
or with `--brief` what `tp brief ID` prints, so the task's refs are read in the same call. With
nothing ready it exits 3 with the details `tp next` gives and changes nothing; `--branch` or
`--brief` without `--start` is `E_USAGE`. `tp done` and `tp approve` then name what comes next:

```json
{"ok": true, "data": {"id": "T-0012", "status": "done", "title": "Session model",
  "next": {"id": "T-0013", "title": "Session expiry"}}}
{"ok": true, "data": {"id": "T-0013", "status": "done", "title": "Session expiry",
  "next": null, "waiting": {"blocked": ["T-0014"], "awaiting_approval": ["C-0002"]}}}
```

`next` is the `id` and `title` of the task `tp next` would print now, or `null`; with `null`,
`waiting` holds the non-empty members of `tp next`'s exit-3 details (`doing`, `blocked`,
`awaiting_approval`, `needs_decision`, `human_owned`, `waiting_on_projects`), `{}` when nothing is
left. Naming the next task never fails the close: where `tp next` would refuse, as on an
unreconciled plan, `waiting` holds `refused`, the error it would give. `--full` adds neither.
A person reads one more line, `next: ID TITLE`, when there is a next task; `--quiet` prints the
id alone, as before.

Measured on this repository's own store, in characters of JSON, `tp list` went from 218,677 in
0.9.0 (117 tasks) to 1,723 (11 open rows), and one task loop (`next --start`, `note`, `verify`,
`done`) from 7,486 to 2,275, in four calls where 0.9.0 took six or seven.
`tests/test_output_budget.py` holds the saving: the lean loop stays under 40% of the same loop
with `--full`, and `tp list` over 100 tasks under 4,000 characters.

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Validation or usage error |
| 2 | Verify gate failed (`E_VERIFY_FAILED`; the output tail is in `details`) |
| 3 | Nothing to return (`next` with no ready task, `list --fail-empty`) |
| 4 | Not found (including no `.plan/` store) |
| 5 | Store locked or corrupt |

The error codes 0.3.0 adds, each exit 1, each with a `hint` naming the fix:

| Code | When |
| --- | --- |
| `E_STORE_FEATURE` | The store's `features` line names a feature this `tp` does not know; reads still work |
| `E_TP_TOO_OLD` | This `tp` is older than the store's `min_tp_version`; reads still work |
| `E_PROTECTED_PATH` | `tp done` of a task that changed a protected path it is not allowed |
| `E_SIGNOFF_MISSING` | `tp done` of a task whose required sign-offs are missing, failed or stale |
| `E_SIGNOFF_ACTOR` | `tp attest` by the actor who started the task |
| `E_OPEN_QUESTIONS` | `tp unblock` of a task waiting on a decision whose questions are open |
| `E_OPEN_DECISION` | `tp done` or `tp approve` of an item with a decision handed to the agent and not yet settled |
| `E_PREFLIGHT` | `tp preflight`, or `tp start` running it, found a failing check |
| `E_RUN_OPEN` | `tp run start` while another run is open |
| `E_GIT` | A git step failed: `--commit-plan`'s commit, a branch, or reading the diff |

The error codes 0.4.0 adds, each with a `hint` naming the fix:

| Code | Exit | When |
| --- | --- | --- |
| `E_REGISTRY` | 1 | The registry file is not valid TOML, a newer version, breaks a rule, or a relative path's `base_env` variable is unset |
| `E_UNKNOWN_PROJECT` | 4 | A project name the registry does not hold |
| `E_PROJECT_UNAVAILABLE` | 4 | A registered project whose root holds no `.plan/` on this host |
| `E_VISIBILITY` | 1 | A public store naming a private project, or one whose visibility cannot be read |

## Shell completion

Emitted rather than installed. zsh, written once to a file on its `fpath`:

```bash
_TP_COMPLETE=source_zsh tp > "${ZDOTDIR:-$HOME}/completions/_tp"
```

PowerShell, a line in `$PROFILE`:

```powershell
$env:_TP_COMPLETE = 'source_powershell'; tp | Out-String | Invoke-Expression; Remove-Item Env:_TP_COMPLETE
```
