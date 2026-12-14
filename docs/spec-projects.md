# Projects — reaching other stores: Implementation Spec

Nov 27, 2026 · @owner · built for 0.4.0, not yet released

## 1. Overview & goals

Each repository keeps its own `.plan/`, committed with its code (see [spec.md](spec.md)). People
who run several related repositories already point `tp` at a neighbour with `--root ../other`, to
read its plan or post a task into it. This spec makes that a first-class feature: a per-host
**registry** of named projects, addressing by name, a dependency on another project's task, and a
board across projects. Storage stays per repository.

### Goals

1. Address any registered project by name: `--project api`, or a qualified id `api:T-0012`.
2. Let a task wait on another project's task, with readiness that is stable and checkable.
3. One read-only board across every project, or a group of them.
4. A write into another project obeys that project's rules, not the caller's.
5. A public repository can never commit the name of a private one.

**Non-goals:** a central store; moving data between stores; writes that span two stores
atomically; syncing the registry between hosts; refs into another repository's files.

### Why not one central store

The store's design depends on living beside the code: verify commands run in the repository
root, refs are paths relative to it, `merged_in` and commit trailers need a shared history,
branches carry the plan with them, and each store's `config.toml` is strict about its own
settings. A central store would break each of these. A registry adds reach without moving data.

## 2. The registry

One TOML file, read by every `tp` on a host. It names private projects, so it is never committed
to a public repository. Keeping it in a private repository is the recommended way to share one
registry between hosts (see "Using it on another host" below).

### Location

The first that applies:

1. `TP_REGISTRY`, a path to the file.
2. Windows: `%APPDATA%\taskplan\projects.toml`.
3. Elsewhere: `$XDG_CONFIG_HOME/taskplan/projects.toml`, or `~/.config/taskplan/projects.toml`
   when `XDG_CONFIG_HOME` is unset. This includes macOS.

The function that locates it takes the environment and the home directory as parameters, so tests
never touch the real file. No new dependency: `platformdirs` is not needed for three cases.

`TP_REGISTRY` takes a local path only in 0.4.0. A later version may accept an `https://` URL, with
the last copy fetched kept locally for use offline, so the registry can be served without a
redesign. Nothing in 0.4.0 depends on that.

### Format

```toml
version = 1
base_env = "SHARES_ROOT"            # optional: relative paths resolve against this variable

[projects.api]
path = "projects/acme/api"          # relative to $SHARES_ROOT
group = "services"

[projects.infra-plan]
path = "projects/acme/infra-plan"
group = "coordination"

[projects.dotfiles]
path = "C:/src/dotfiles"            # absolute paths are allowed too
group = "machine"
```

| Key | Rule |
| --- | --- |
| `version` | required; `1`. A higher number is refused with `E_REGISTRY` naming the upgrade |
| `base_env` | optional; the name of an environment variable. Relative `path`s resolve against its value. A relative path while the variable is unset is `E_REGISTRY` |
| `projects.<name>` | name matches `^[a-z][a-z0-9-]*$`; unique by TOML's own rules |
| `path` | required; `/` separators on every platform; relative only with `base_env` |
| `group` | optional; same pattern as a name. Used only for filtering |

Unknown keys are refused, as `config.toml`'s are. `base_env` exists so one file's paths hold on
every host when the tree below a root is identical but the root is not: generate the file once,
from wherever the project list is kept, and each host's variable does the rest.

### Identity

A project's name is its key in the registry, and nowhere else. A store does not record its own
name. To learn the name of the store `tp` is acting on, `tp` looks up its resolved root among the
registry's resolved paths, comparing as `pathlib` does (case-insensitive on Windows). A store whose
root is in no entry is **unregistered**: it can still read and write registered projects, but none
can address it.

### Commands

| Command | Purpose |
| --- | --- |
| `tp projects list [--group G]...` | Every entry: name, group, resolved root, and `available` (the path holds a `.plan/`) |
| `tp projects add NAME PATH [--group G]` | Add or replace an entry. PATH is resolved against the current directory, then stored relative to the base root when it lies under it, else absolute |
| `tp projects base VAR` | Set `base_env`; refused while relative paths depend on a different variable |
| `tp projects rm NAME` | Remove an entry |
| `tp projects check [--portable]` | Report entries whose path is missing, holds no `.plan/`, or resolves to the same root as another; exit 1 on problems. `--portable` also reports every absolute path, and relative paths with no `base_env` |
| `tp init --register NAME [--group G]` | `tp init`, then `projects add` for the new root |

`add` and `rm` take a lock beside the file (`projects.toml.lock`) and replace it atomically, as the
store's writes do. A repository holding the registry ignores the lock file. Comments in the file
are not kept by `add` and `rm`.

### Using it on another host

The recommended setup keeps the registry in a private repository that every host clones, with
`base_env` set and every path relative to it, and each host's shell profile exporting
`TP_REGISTRY` to its path in that clone. Moving to a new host then takes:

1. Clone the repositories, including the one holding the registry, at the same paths under the
   root.
2. Set the root variable named by `base_env`, and `TP_REGISTRY`.
3. `tp projects check --portable` confirms every entry resolves.

The registry needs no export or import step: a change made with `tp projects add` on one host is
committed and pushed like any other file, and pulled on the next. The stores travel the same way,
since each `.plan/` is committed with its code. Work left uncommitted on the old host, including a
foreign write (section 4) not yet committed in its target, stays there.

## 3. Addressing

### `--project NAME`

A global option, with `TP_PROJECT` as its variable. It resolves the name to a root and then
behaves exactly as `--root` with that path. Both `--project` and `--root` given is `E_USAGE`. An
unknown name is `E_UNKNOWN_PROJECT` (exit 4); a known one whose path holds no `.plan/` is
`E_PROJECT_UNAVAILABLE` (exit 4).

### Qualified ids

`NAME:ID`, such as `api:T-0012`, is accepted wherever a command takes a single task, milestone or
doc id as its subject: `show`, `brief`, `note`, `start`, `done`, `edit`, `block`, `unblock`,
`cancel`, `reopen`, `verify`, `ask`, `answer`, `attest`, `approve`, `changes`, `export task`,
and `doc show`, `doc link` and `doc status`. It means `--project NAME ID`. The id arguments'
typer callback strips the prefix and aims the command at the project, so no command body changes.
A qualified id beside `--root` is accepted when `--root` names the project's own root.

- One command acts on one store. Two qualified ids naming different projects, or one that
  disagrees with `--project`, is `E_USAGE`.
- A qualified id naming the current store's own project is the same as the bare id.
- `depends_on` stays local and unqualified. A wait on another project is `waits_on` (section 5).
- Ids in output stay bare inside the store. Output from `--all-projects` qualifies them.

## 4. Writing into another project

A command is **foreign** when the store it acts on is not the one found from the current
directory: reached by `--project`, a qualified id, `--root`, or `TP_PROJECT` / `TP_ROOT`. A
**foreign write** is any write by a foreign command. A directory inside another store's tree finds
that store, as `tp` always has.

### The target's rules apply

Settings are loaded from the **target's** `.plan/config.toml`. So the target's `require_verify`,
`signoff_rules`, `checkpoint_after_tags`, `max_rounds`, `approve_requires_tty`, feature floor and
the rest govern the write. The caller's `config.toml` plays no part.

Environment variables would let the caller's session weaken the target, so a foreign command,
read or write, reads only `TP_JSON`, `TP_QUIET`, `TP_VERBOSE`, `TP_ACTOR`, and the `TP_ROOT` /
`TP_PROJECT` that aim it, from the environment. Every other `TP_*` variable is ignored, with one
debug line (`--verbose`) naming each one ignored. `TP_REGISTRY` is not a setting and still applies.

### Verify runs in the target

A verify command runs with the target's root as its working directory and the target's
`verify_shell` and `verify_timeout`, exactly as if `tp done` were run there.

### Git state of the target

Before a foreign write, `tp` asks the target's git:

| State | Result |
| --- | --- |
| A merge, rebase, cherry-pick or revert in progress | refused, `E_GIT` |
| On the target's `main_ref` | a warning on stderr; the write goes ahead |
| Changes outside `.plan/` | a warning on stderr; the write goes ahead |
| Not a git repository | no check |

Every foreign write also warns that the change is left uncommitted in the target. `tp` never
commits there. Reads are never checked: a target mid-merge can still be listed and shown.

The JSON envelope of any foreign command gains a top-level `target`, beside `data`, so a caller
can tell its user where the command acted:

```json
{"ok": true, "data": {}, "target": {"root": "/srv/acme/api", "project": "api"}}
```

`project` is null when the command was aimed with `--root`. A command on the current directory's
store has no `target`, so its output is unchanged.

### Recording the origin

Events gain an optional field, `origin`: the registered name of the store the write came from, or
`"unregistered"`. It is left out on a write that is not foreign, so stores that never receive one
are written exactly as 0.3.0 writes them. Visibility (section 6) can replace the name with
`"external"`.

## 5. Waiting on another project: `waits_on`

### Field

`waits_on: list[str]` on a task, each entry a qualified id `NAME:ID`. Omitted while empty, like
every field added after 0.1.0. A store holding any `waits_on` registers the store feature
`waits-on`, because an older `tp` would read such a task as ready.

| Command | Adds |
| --- | --- |
| `tp add ... --wait NAME:ID` | repeatable |
| `tp edit ID --add-wait NAME:ID --rm-wait NAME:ID` | repeatable |
| `tp add --from-file` | key `waits_on`, a list |

### What "done" means across projects

A remote task's state is read from the target's **committed** plan on the target's `main_ref`, not
from its working tree. A task done on a feature branch, or done but not yet committed, does not
release anyone. This makes readiness stable while the other repository is mid-edit, and the same
on every host that has the same commits.

Reading, per project, once per command:

1. Resolve the name through the registry.
2. The project's working-tree `.plan/config.toml` gives its `main_ref` (default `main`): the
   committed one cannot be found without knowing the ref first. A `main_ref` that names no commit
   makes the project unavailable.
3. `.plan/`'s place inside its repository is found as `tp changes` finds it (`plan_prefix`).
4. `git show MAIN_REF:PREFIX.plan/config.toml` gives the committed `visibility`; a missing file or
   key means public, a file that is not valid TOML means unreadable (private).
5. `git show MAIN_REF:PREFIX.plan/tasks.jsonl` gives the tasks; a missing file means none.

`remote.read_committed` does this; `waits.WaitReader` caches it per project for one command.

Each `waits_on` entry resolves to one state:

| State | Meaning | Satisfies the wait |
| --- | --- | --- |
| `done` | the task is `done` on `main_ref` | yes |
| `open` | it exists on `main_ref` with another status (reported) | no |
| `missing` | the project is readable but `main_ref` has no such id | no |
| `unavailable` | unknown name, no path, no `.plan/`, not a git repository, or no `main_ref` | no |

`cancelled` does not satisfy a wait, as it does not satisfy `depends_on` today. If the work is no
longer needed, remove the wait.

### Where it applies

- **Readiness.** A task is ready only when every `depends_on` is done *and* every `waits_on`
  resolves to `done`. `tp next`, `list --ready` and `status` follow.
- **`tp start` and `tp done`** refuse with `E_DEPS_NOT_DONE`, as they do for `depends_on`.
  `details.pending` lists each unsatisfied wait with its state. `tp start --force` passes as it
  does today.
- **`tp add` / `tp edit`** check each new wait against the target's **working tree**, so you can
  wait on a task created a moment ago. An id found nowhere is `E_NOT_FOUND`. An unavailable
  project is accepted with a warning, so a wait can be added on a host that lacks the other clone.
- **`tp show`** lists each wait with its state. `tp status` adds `waiting_on_projects`: the open
  tasks held only by waits, with each wait's state.
- **`tp check`** reports these. Warnings go to stderr and, in JSON, to `data.warnings`:

| Problem | Severity |
| --- | --- |
| `waits-on-missing`: the project is readable but no such id exists in its working tree | error |
| `waits-on-self`: the qualified id names this store's own project; use `depends_on` | error |
| `waits-on-visibility`: see section 6 | error |
| `waits-on-unavailable`: the project cannot be read on this host | warning, exit 0 |

  An unavailable project is a warning so a container holding one repository can still pass
  `tp check`.

- **Export.** The board gains a "Waiting on other projects" section listing each wait and its
  state. Task export lists the waits under the dependencies.

Cycles that span projects are not detected in 0.4.0; see section 9.

## 6. Visibility

A store declares in its own `config.toml`:

```toml
visibility = "private"     # or "public"; unset counts as public
```

**Rule:** a store may hold a `waits_on` entry naming project P only when the store is `private`,
or P is `public`. `tp add --wait` and `tp edit --add-wait` refuse otherwise with `E_VISIBILITY`
(exit 1), and `tp check` reports `waits-on-visibility`.

- **Unset counts as public.** A public repository needs no setting to be protected. Only a store
  that opts in by setting `private` can name private projects.
- **The target's visibility** is read from its committed `config.toml` on `main_ref`. When the
  target cannot be read, it counts as private, so a public store cannot add a wait to an
  unavailable project.
- **Origins.** A foreign write from a private store into a public one records
  `origin = "external"`, never the private name.
- **Out of reach:** free text such as titles, notes and descriptions. `tp` cannot police prose;
  visibility protects only the fields `tp` itself writes.
- Group names live only in the registry, so they never reach a store.

`visibility` is a 0.4.0 setting: older versions refuse a `config.toml` naming it, per the strict
settings contract. It is a run setting like the others (`TP_VISIBILITY`), so a foreign command,
which reads no such variable, always takes the target's from its file. The rule lives in
`visibility.check_wait`; `waits_on` (section 5) is its first user.

## 7. The board across projects

`--all-projects` on `status` and `list`, with `--group G` (repeatable, or comma-separated) to
narrow it. Both read each project's **working tree**, since the board is a live view. Waits use
`main_ref` because they must be stable; a board must be current.

- `tp status --all-projects`: one row per project with name, group, counts by status, the doing
  tasks, ready count, next, blocked count and the count held by waits. An unavailable project is
  a row with `available: false` and its error, never a failure of the whole command.
- `tp list --all-projects [filters]`: the usual filters, applied per project, `--limit` across
  all of them; each task's `id` qualified (`api:T-0012`) and `project` added. Its `data` is
  `{"tasks": [...], "unavailable": [{"name", "code", "message"}]}`, and each unavailable project
  is also a warning on stderr.
- `--all-projects` with `--project` or `--root` is `E_USAGE`, as is `--group` without it. It needs
  no store in the current directory.
- `tp next` takes no `--all-projects`. An agent works in one repository at a time.

JSON:

```json
{"ok": true, "data": {"registry": "...", "projects": [
  {"name": "api", "group": "services", "root": "...", "available": true,
   "status": {"counts": {"todo": 4, "doing": 1}, "doing": ["T-0012"], "ready": 2,
              "next": "T-0014", "blocked": 0, "waiting": 1}},
  {"name": "infra-plan", "group": "coordination", "root": "...", "available": false,
   "error": {"code": "E_PROJECT_UNAVAILABLE", "message": "..."}}
]}}
```

A store's own settings are read for each row, as for a foreign command. An unknown setting in one
project's `config.toml` makes that row unavailable with `E_VALIDATION`, not the whole board.
`board.py` builds the rows; one `WaitReader` serves every project, so a project waited on by
several is read from git once.

## 8. Errors, compatibility and Claude Code

### New error codes

| Code | Exit | When |
| --- | --- | --- |
| `E_REGISTRY` | 1 | the registry file is malformed, a newer version, or a relative path has no `base_env` value |
| `E_UNKNOWN_PROJECT` | 4 | a name not in the registry |
| `E_PROJECT_UNAVAILABLE` | 4 | a registered project whose path holds no `.plan/` |
| `E_VISIBILITY` | 1 | a wait a public store may not hold |

### Compatibility

| Uses | Needs | Why |
| --- | --- | --- |
| The registry, `--project`, qualified ids, `--all-projects` | nothing in the store | they change no store data |
| A foreign write | 0.2.0 to read the target afterwards | `origin` on events is an unknown field that 0.2.0 keeps |
| `waits_on` | 0.4.0 to write | registers the feature `waits-on`; 0.3.0 refuses writes with `E_STORE_FEATURE` |
| `visibility` | 0.4.0 to read or write | 0.3.0 refuses a `config.toml` naming an unknown setting |

`tp features` lists `waits-on` (data) and `visibility` (setting).

### Claude Code integration

- The skill gains a short section: `--project`, qualified ids, `--wait`, and that a foreign write
  is left uncommitted in the target for that repository's own workflow to commit.
- The SessionStart brief gains a "Waiting on other projects" block: each task held by a wait,
  with its unsatisfied waits and their states, at most three and then how many more, within the
  existing 2,000-character cap. A held task does not count as ready in the brief.
- No new hooks. Both stay scoped to the current store; the Stop hook does not count a held task
  as ready, so it does not keep Claude working on one.

### Modules

One responsibility each, with git, the environment and the home directory injected:

| Module | Holds |
| --- | --- |
| `registry.py` | locate, parse, validate, lock and rewrite the registry file |
| `projects.py` | resolve a name to a root; the reverse lookup for identity; parse `NAME:ID` |
| `remote.py` | read another store's committed `config.toml` and `tasks.jsonl` at a ref through git |
| `waits.py` | resolve `waits_on` entries to states; the readiness and `check` rules |
| `visibility.py` | the visibility rule and the origin rewrite |
| `foreign.py` | detect a foreign write; the environment filter; the target's git-state check |
| `board.py` | the `--all-projects` rows |
| `commands/projects.py` | the `tp projects` command group |

## 9. Milestones, open questions and out of scope

| # | Milestone | Done when | Verify |
| --- | --- | --- | --- |
| P1 | Registry | location, format, validation, `tp projects` and `init --register`; tests use a temp registry via `TP_REGISTRY` | `uv run pytest tests/test_registry.py -q` |
| P2 | Addressing | `--project`, `TP_PROJECT`, qualified ids on every listed command, identity lookup | `uv run pytest tests/test_projects.py -q` |
| P3 | Foreign writes | target settings, environment filter, verify in the target, git-state check, `origin` | `uv run pytest tests/test_foreign.py -q` |
| P4 | Visibility | setting, rule, origin rewrite, `E_VISIBILITY` | `uv run pytest tests/test_visibility.py -q` |
| P5 | `waits_on` | field, feature registration, committed reads, states, readiness, start/done, check, export | `uv run pytest tests/test_waits.py -q` |
| P6 | Board | `status` and `list` with `--all-projects` and `--group`; unavailable rows | `uv run pytest tests/test_board.py -q` |
| P7 | Docs and skill | README section, skill section, SessionStart line, `tp features` entries | `uv run pytest -q && prek run --all-files` |

P4 lands before P5 so that no release can write a wait without the visibility check.

Tests build two or three stores under `tmp_path`, each its own git repository with commits made in
the test, and a registry pointing at them. No test reads the real registry or the real repository.

### Decisions

- [x] Where the registry lives: a file, kept in a private repository and reached through
  `TP_REGISTRY`. A served registry is left for later (section 2, "Location").
- [x] Foreign write on the target's `main_ref`: warn and go ahead.
- [x] `cancelled` does not satisfy a wait, matching `depends_on`; remove the wait instead.
- [x] `tp export board --all-projects`: later, once the board's shape has settled.
- [x] `waits_on` reads the target's `main_ref` only; no wait names a ref of its own.

### Out of scope for 0.4.0

- A central store, or copying tasks between stores.
- Cycle detection across projects (needs every project readable at once; a later
  `tp check --all-projects` could do it).
- Writes that change two stores in one command.
- Syncing the registry between hosts; keep it in a private repository instead.
- A registry served over HTTP, and `TP_REGISTRY` taking a URL.
- `tp export board --all-projects`.
- Refs into another repository's files, and briefs that pull them in.
