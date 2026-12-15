# Commands

Every `tp` command and what it is for.

## Commands

`tp --help` lists its 13 entries in plain text under four headings: Work (`task`, `question`),
Views (`status`, `tree`, `mine`, `ui`), Plan (`plan`, `doc`, `run`, `projects`) and Setup
(`store`, `hook`, `init`). `tp task --help` lists the loop under Loop, then Manage and Owner. The
old top-level names still run, hidden from both.

| Command | Purpose |
| --- | --- |
| `tp init [--prefix T] [--claude] [--force \| --refresh] [--instructions-file PATH] [--settings-file PATH] [--no-stop-hook] [--no-loop-script] [--scope project\|user] [--register NAME [--group G]]` | Create `.plan/`, and in a git repository the merge driver; with `--claude`, the Claude Code integration (`--refresh` implies it); with `--register`, add it to the registry |
| `tp projects list\|add\|rm\|base\|check\|refresh` | This host's registry of projects (see [Projects on this host](projects.md#projects-on-this-host)) |
| `tp add TITLE [--kind K] [--parent \| --inbox] [--park] [--dep ID]... [--priority N] [--verify CMD] [--accept TEXT]... [--doc ID]... [--ref PATH]... [--tag T]... [--meta k=v]... [--desc TEXT \| --desc-file PATH] [--owner agent\|human]` | Create a task; prints its id |
| `tp add --from-file tasks.yaml` | Bulk-create from YAML or JSON; `key` names let tasks refer to each other; `meta` is a mapping or a list of `key=value` strings |
| `tp next [--parent ID] [--start [--branch] [--brief]]` | The single highest-priority ready task (priority, then a focused milestone's work, then id); `--start` claims it as `tp start ID` would, `--brief` then prints its brief |
| `tp start ID [--force] [--branch]` | `todo`/`blocked` → `doing`; `--branch` cuts the task's branch first |
| `tp done ID [--commit SHA \| --commit-head] [--skip-verify --reason TEXT] [--force-start] [--timeout S] [--commit-plan \| --fold-plan]` | Verify gate, then → `done`; `--commit-plan` commits `.plan/`, `--fold-plan` amends it into the work commit; names the next task |
| `tp approve ID [--note TEXT] [--timeout S] [--commit-plan]` | Close a checkpoint, as a person at a terminal; names the next task |
| `tp preflight` | Check a clean tree, not on `main_ref`, and the project's `preflight` commands |
| `tp verify ID [--timeout S]` | Run the verify command without changing status; on a done or cancelled task, write nothing (`"recorded": false`) |
| `tp ask ID TEXT` / `tp answer ID N TEXT` / `tp questions [--open]` | Record a question, its answer; list them |
| `tp ask ID TEXT --option ... [--recommend KEY] [--blocking]` / `tp decide ID N KEY\|--recommended\|--agent` / `tp decisions` | Record a decision, settle it; list those waiting on the owner |
| `tp block ID --reason TEXT [--needs-decision]` / `tp unblock ID [--reset-rounds]` | → `blocked` / back to `todo`; `--reset-rounds` needs a person at a terminal |
| `tp cancel ID --reason TEXT` / `tp reopen ID --reason TEXT` | → `cancelled` / `done` → `todo` |
| `tp park ID --reason TEXT [--with-dependents]` / `tp unpark ID [--parent ID \| --inbox] [--with-dependencies]` | Set a task aside off the critical path, under the Parked milestone / bring it back (see [Parking](store.md#parking-work-off-the-critical-path)) |
| `tp note ID TEXT` | Append a timestamped note |
| `tp edit ID [--title] [--parent ID \| --no-parent] [--priority] [--verify] [--desc] [--add-dep] [--rm-dep] [--add-accept] [--rm-accept] [--add-file] [--add-ref] [--rm-ref] [--meta k=v] [--tag] [--allow-path GLOB] [--rm-allow-path GLOB] [--owner agent\|human]` | Update fields; `--rm-accept` names a criterion exactly; `--allow-path` needs a person at a terminal |
| `tp show ID [--blind]` / `tp list [filters] [--all] [--parked] [--full-rows] [--fail-empty]` / `tp status` | Read the store; `--blind`: only what the task asks. `list` shows the open tasks (todo, doing, blocked) unless `--status` names others or `--all` asks for every status; `--parked`: only parked tasks; `--full-rows`: task objects in place of rows (see [Output and exit codes](output.md#output-and-exit-codes)). `status` opens with progress, and adds `progress`, `awaiting_signoff`, `needs_decision`, `open_questions`, `waiting_on_projects` |
| `tp status --all-projects [--group G] [--sort name\|done\|milestones] [--desc]` / `tp list --all-projects [filters] [--group G]` | The board across every registered project; ids qualified (see [Projects on this host](projects.md#projects-on-this-host)) |
| `tp reconcile [--apply FILE [--commit-plan]]` | List the open items with no milestone, with hints and the milestones to choose from; `--apply` moves them from a YAML file in one transaction (see [Requiring a milestone](store.md#requiring-a-milestone)) |
| `tp tree [ID] [--all] [--done] [--focus] [--lines]` / `tp tree --all-projects [--focus] [--group G] [--sort ...]` | Every milestone with its health, and each task's state and who holds it (see [Tree, focus and the owner's queue](views.md#tree-focus-and-the-owners-queue)) |
| `tp mine [--now] [--all-projects [--group G]]` | Everything waiting on the owner, what can be done now first, ranked by how much each frees |
| `tp unlock ID` | What stands between a task or milestone and done, across projects: the chain, who holds each part, and a summary line |
| `tp focus ID...` / `tp unfocus ID... \| --all` | Mark the milestones being driven to completion; a view, it limits nothing |
| `tp ui [--group G] [--project NAME] [--start here\|projects\|mine]` | Every project, the owner's queue across them, and what unlocks a milestone, as a full-screen app (see [The TUI](tui.md#the-tui-tp-ui)) |
| `tp open ID --terminal\|--browser\|--claude [--link N] [--print]` | Launch at the task's project root; nothing from the task's text is run |
| `tp check [--commits]` | Validate the store; exit 1 on problems. `--commits`: every done task is on `main_ref` |
| `tp trailer ID...` | Print `Task: ID` commit-message trailers, one per line |
| `tp renumber ID` | Give a task the next free id and rewrite every reference to it, after two branches added one id (see [Merging plans](git.md#merging-plans)) |
| `tp merge-file tasks\|events BASE OURS THEIRS` | The git merge driver for `.plan/tasks.jsonl` and `.plan/events.jsonl`, which `tp init` installs |
| `tp scrub-output` | Blank the verify output tails stored in `tasks.jsonl` |
| `tp attest ID --role ROLE --result pass\|fail [--note TEXT]` | Sign off a doing task, as anyone but its builder |
| `tp brief ID [--blind] [--max-chars N] [--with-parent]` | The task with the doc sections its refs name, its docs and done dependencies |
| `tp changes ID` | The files the task's branch changed, and the path rules each matches |
| `tp features` | Every feature this `tp` knows, since when, what switches it on, and whether this store uses it |
| `tp log [--task ID] [--since TS]` | The audit log |
| `tp doc new TITLE --kind spec\|plan\|adr\|note [--from-file PATH]` | Create a doc |
| `tp doc list` / `show` / `link DOC TASK...` / `status ID draft\|approved\|superseded` | Manage docs |
| `tp stats [--by tag\|kind\|parent\|actor\|meta:KEY] [--since DATE] [--run ID]` | Measures of closed tasks per group |
| `tp run start [--label TEXT]` / `tp run end [--reason TEXT]` / `tp run show ID` / `tp run list` | Group a run's events, and report on it |
| `tp export board\|task ID\|doc ID\|plan\|run ID [-o PATH]` / `tp export all --dir PATH` | Markdown export (read-only) |
| `tp import markdown PLAN.md` | One-way bootstrap from a `## heading` / `- [ ]` checklist |
| `tp hook session-start` / `tp hook stop` | Claude Code hook entry points |

`tp show ID --blind` is the view for a verifier that must judge the work against the task, not
against the builder's reasoning: the title, description, acceptance criteria, verify command,
refs and linked docs, and no notes, files, last verify, commit, branch or approval. Its JSON has
the same reduced shape; `tp export task ID --blind` renders it as markdown.

Export options: `--status S` (repeatable filter), `--include-notes` / `--no-notes` (default: the
last three notes per task), `--include-meta`, `--no-timestamp`, and `--template PATH` for a Jinja2
template (install the `taskplan[templates]` extra). Output is deterministic, so re-exporting an
unchanged store with `--no-timestamp` produces no diff.

To keep a board such as `TODO.md` in the repo, set `board_file = "TODO.md"` in
`.plan/config.toml` rather than exporting it by hand or in a commit hook. Every `tp` command that
changes a task then re-renders it, under the store's lock, as `tp export board --no-timestamp`
would. The board never lags the store, not while a verify command runs and not at commit time.
