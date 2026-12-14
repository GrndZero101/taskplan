# Projects on this host

One registry, many repositories: `tp` across every project.

## Projects on this host

Each repository keeps its own `.plan/`. The **registry** names them, so `tp` can reach one by name
from anywhere: one TOML file per host, never part of a store.
[docs/spec-projects.md](../spec-projects.md) is the whole design; 0.4.0 builds it in stages, and
the registry is the first.

```bash
tp projects base SHARES_ROOT                  # relative paths resolve against $SHARES_ROOT
tp projects add api ../api --group services   # PATH is relative to the current directory
tp init --register web --group services       # create a store and register it in one step
tp projects list --group services             # name, group, root on this host, has a store
tp projects check --portable                  # missing paths, no store, shared roots, absolute paths
tp projects refresh --group services         # tp init --claude --refresh in each; commits nothing
tp projects sync api web                     # git fetch in each; branch, ahead/behind, dirty tree
tp projects sync --pull                      # and fast-forward each clean one that is only behind
tp projects sync --push                      # and push each one that is only ahead, never forced
tp projects rm web
```

Once registered, a project is reachable from any directory. `--project NAME` (or `TP_PROJECT`)
aims a whole command at it, in place of `--root`, and a qualified id such as `api:T-0012` does the
same for any command that takes a task or doc id. The project's own `.plan/config.toml` governs
the command, so its prefixes and rules apply:

```bash
tp --project api add "Expose the token endpoint" --verify "uv run pytest -q"
tp show api:T-0012
tp note api:T-0012 "the client side is ready"
tp doc show api:D-0003
```

`--project` and `--root` together are `E_USAGE`, as is a qualified id naming another project than
`--project`. An unknown name is `E_UNKNOWN_PROJECT`, and a name whose root holds no `.plan/` on
this host `E_PROJECT_UNAVAILABLE`, both exit 4.

A command aimed at another project's store is **foreign**, and that store's rules hold firm:

- Only `TP_JSON`, `TP_QUIET`, `TP_VERBOSE`, `TP_ACTOR`, `TP_ROOT`, `TP_PROJECT`, `TP_ICONS`,
  `TP_TREE_LINES` and `TP_FULL` are read from the environment, so `TP_REQUIRE_VERIFY=false` set
  for your own project cannot loosen theirs.
- A verify command runs in their root, with their `verify_shell` and `verify_timeout`.
- A write is refused with `E_GIT` while their repository is mid-merge, rebase, cherry-pick or
  revert. It warns when they are on `main_ref` or have changes outside `.plan/`, and always that
  the change is left uncommitted there: `tp` never commits in another repository.
- Each event it writes carries `origin`, your store's registered name or `unregistered`.
- The JSON envelope gains `"target": {"root": ..., "project": ...}` beside `data`.

A task can **wait** on a task in another registered project. Unlike `--dep`, the wait is satisfied
only when that task is done *on the other project's `main_ref`*, as committed: done on a branch,
or done but not committed, releases no one, so every host that has pulled sees the same answer.

```bash
tp add "Use the token endpoint" --wait api:T-0012 --verify "uv run pytest -q"
tp edit T-0007 --add-wait api:T-0013 --rm-wait api:T-0012
tp show T-0007          # waits: the state of each, done / open / missing / unavailable
tp status               # waiting_on_projects: each held task and its unsatisfied waits
```

A held task is never ready, so `tp next`, `tp list --ready`, the board and the hooks pass it by,
and `tp start` and `tp done` refuse it with `E_DEPS_NOT_DONE` (`tp start --force` still passes).
`tp approve` refuses a held checkpoint the same way, a wait on a project this host has not
registered included, and the hint names the `tp edit ID --rm-wait ENTRY` that drops the wait.
A cancelled task does not release a wait; remove the wait instead. `--wait` refuses this store's
own project (use `--dep`), an id the project does not have (`E_NOT_FOUND`), and, from a public
store, a private or unreadable project (`E_VISIBILITY`). A project that cannot be read on this host
is accepted from a private store, with a warning. `tp check` reports `waits-on-missing`,
`waits-on-self` and `waits-on-visibility`, and warns of `waits-on-unavailable` without failing, so
a container holding one repository still passes. Bulk files take `waits_on: [api:T-0012]`.

The **board across projects** reads every registered project, from any directory:

```bash
tp status --all-projects                      # a row per project: progress, left, focus, yours, agents...
tp status --all-projects --group trust        # only some groups; repeat or comma-separate
tp status --all-projects --sort done --desc   # furthest along first; also name, milestones
tp list --all-projects --ready                # ready tasks everywhere, ids such as api:T-0012
tp unlock M-0001                              # what stands between a milestone and done, across projects
```

Each row has the project's bar and percent done, the work left, its milestones done out of all (and
their percent, when the terminal is wide enough), its focus percent, and who holds the open work:
You (waiting on the owner), Agents (ready or doing), Blocked (blocked or stuck) and Held (waiting on
another project). The JSON's `status` gains `yours`, `agents`, `blocked_or_stuck` and `held`, every
existing key unchanged. An `all projects` row totals the work, which the JSON has as `data.totals`,
and each project's figures are in its `status.progress`. A registered project with no `.plan/` is
listed on one `without a plan:` line rather than a row. One that cannot be read, or whose
`config.toml` names a setting this `tp` does not know, is a row marked `unreadable` with its error
below the table, never a failure of the whole board. Rows go by name; `--sort done` orders them by
percent done and `--sort milestones` by percent of milestones done, lowest first, `--desc` highest
first, ties by name, and a project with no figure to sort on last. The board reads working trees, as
a live view should; waits still read each project's committed `main_ref`.

A store declares `visibility = "private"` in its `.plan/config.toml`; unset, it counts as
public, so a public repository needs no setting to be protected. A public store may never name a
private project in what it commits, and a write from a private store into a public one records
its origin as `external`, never its name. Titles, notes and descriptions are free text that `tp`
cannot police.

The file is `TP_REGISTRY` when set, else `%APPDATA%\taskplan\projects.toml` on Windows, else
`$XDG_CONFIG_HOME/taskplan/projects.toml` or `~/.config/taskplan/projects.toml`:

```toml
version = 1
base_env = "SHARES_ROOT"

[projects.api]
path = "projects/acme/api"
group = "services"
```

`add` stores a root that lies under `$SHARES_ROOT` relative to it, and any other root absolute.
With every path relative, one file holds on every host whose tree below the root is the same: keep
it in a private repository that each host clones, and export `TP_REGISTRY` to its path there.
`tp projects check --portable` reports any path that would tie it to one host. Names and groups
are lower case letters, digits and hyphens. `add` and `rm` rewrite the file under a lock
(`projects.toml.lock`, which a repository holding the file should ignore) and drop its comments.

`tp projects refresh` runs `tp init --claude --refresh` in every registered project, each with its
own saved choices, and reports one entry per project: the files it changed, `unchanged`, or
`skipped` with why (its root is missing on this host, or holds no `.plan/`). A project that fails,
such as one whose settings file is not JSON, does not stop the rest; the command then exits 1 with
`E_CHECK_FAILED`, naming each failed project, and every outcome in `details.projects`. It commits
nothing: commit each project's changes in that project.

`tp projects sync [NAME...]` runs `git fetch` in every registered project, or only those named, and
reports where each stands: its branch, upstream, ahead and behind counts, and whether the tree is
dirty. It merges and pulls nothing. A project whose root is missing is `skipped`, one whose branch
has no upstream is `no-upstream`, and each says why. The fetch runs with `GIT_TERMINAL_PROMPT=0`,
ssh in batch mode (unless `GIT_SSH_COMMAND` is set) and a `--timeout` (60 seconds by default), so a
credential prompt or a dead remote fails that project instead of hanging. A failed fetch does not
stop the rest; the command then exits 1 with `E_CHECK_FAILED`, every row in `details.projects`.

With `--pull` it also fast-forwards (`git merge --ff-only`) the checked-out branch of each project
that is clean and only behind, and reports per project, in `pull` and `pull_reason`: `pulled`,
`current` (nothing to pull), or `skipped` with why: a dirty tree, a diverged branch, or the
project's own sync reason. Nothing is ever merged or rebased, and a dirty tree's files are left as
they are. A fast-forward that git refuses is `failed`, and counts toward the exit 1.

With `--push` it also pushes the checked-out branch of each project that is only ahead, to the
remote and branch it tracks (`git push <remote> HEAD:<branch>`), and reports per project, in `push`
and `push_reason`: `pushed`, `current` (nothing to push), or `skipped` with why: a branch that is
behind or diverged, no upstream, or the project's own sync reason. No push ever uses `--force` or
`--force-with-lease`; a dirty tree is no bar, since only commits leave. A push the remote rejects,
or that outlasts `--timeout`, is `failed`, and counts toward the exit 1. With `--pull --push` the
pull runs first, so a branch that is only behind is pulled and then reports `current`.
