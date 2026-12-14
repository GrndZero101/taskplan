# Useful commands

| Command | Purpose |
| --- | --- |
| `tp task show ID` | one task in full, with notes and the last verify result |
| `tp task show ID --blind` | only what the task asks for; what a verifier reads, so it judges the work, not the builder's notes |
| `tp task brief ID` | the task with the doc section each ref names, its linked docs and done dependencies |
| `tp task list --ready` | a row per open task (`id`, `title`, `kind`, `status`, `parent`, `priority`); `--status` and `--all` for closed ones, `--full-rows` for task objects |
| `tp task add "Title" --verify "CMD" --accept "..." --parent M-0001 --dep T-0003` | add a task (`--inbox` in place of `--parent` files it under the Inbox; `--park` adds it parked) |
| `tp plan park ID --reason "..."` / `tp plan unpark ID` | set a task aside off the critical path / bring it back (see reference/reconcile.md) |
| `tp task edit ID --parent M-0002` | move a task to another milestone, keeping its id and history |
| `tp store check` | dangling dependencies, cycles, schema errors |
| `tp plan reconcile` | the worksheet of open orphans and milestones; `--apply FILE --commit-plan` moves them (see reference/reconcile.md) |
| `tp store renumber ID` | give a task the next free id when two clones used one (see reference/git.md) |
| `tp store old-names` | each old command name left in CLAUDE.md, AGENTS.md, `.claude/`, `scripts/` or a verify command, with its new form |
| `tp store export plan -o PLAN.md` | regenerate the human-readable plan |
| `tp store log --task ID` | audit trail |
| `tp store stats --by actor` | per-group measures of closed tasks: time, rounds, failed sign-offs, meta sums |
| `tp run show R-ID` | what a run did, and what waits for a person; `tp store export run` writes it as a page |
| `tp question list --open` | questions still waiting for the owner |
| `tp question decisions` | decisions waiting on the owner, blocking first; `--all` adds settled and delegated ones (see reference/owner.md) |
| `tp status` | counts, what is `doing`, what is next, what is blocked |
| `tp status --all-projects` | one row per registered project, with its percent done, and a total; `--group G` narrows it, `--sort done --desc` puts the furthest along first |
| `tp tree` | the project's percent done, every milestone's health, and each task's state and who holds it; `--all-projects` gives every project's open milestones, a line each |
| `tp mine` | what waits on the owner, actionable first, ranked by what it frees |
| `tp plan unlock ID` | what stands between a task or milestone and done, across projects |
| `tp task open ID --terminal --print` | the command that would open a terminal (or `--claude`, `--browser`) on a task; `tp ui` is the owner's screen |
| `tp --full CMD` | whole task objects, as 0.9.0 printed them, for a script that reads a field the lean output drops; `TP_FULL=1` does the same |

Any id may be given short: `T-1` for `T-0001`, `m-2` for `M-0002`, `api:t-3` for `api:T-0003`.
`tp` stores and prints the full id.

`tp` treats a `TP_*` variable set to the empty string as unset.
