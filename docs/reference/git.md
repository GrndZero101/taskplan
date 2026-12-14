# Git: branches, commits and merging plans

How the plan travels with the code.

## Branches, plan commits and preflight

Four helpers for the git steps every task repeats:

- **`tp start ID --branch`**, or `tp next --start --branch` for the next ready task, refuses unless
  the working tree is clean outside `.plan/` (`E_PREFLIGHT`), then creates and switches to a branch
  named from `branch_template` (default `task/{id}-{slug}`, the slug being the title in lower case,
  words joined by `-`, at most 40 characters, cut at a word boundary) and starts the task. A
  repository that names branches `<type>/<name>` sets `branch_template = "{type}/{id}-{slug}"` in
  `.plan/config.toml`: `{type}` is `fix` for a `bug`, `chore` for a `chore` or `checkpoint`, and
  `feat` otherwise, unless the task's `meta.type` names another (`tp edit ID --meta type=docs`). A
  branch that already exists is `E_CONFLICT`, with a hint. The JSON gains `branch_created`.
- **`--commit-plan`** on `tp done` and `tp approve`: after the store changes, stages `.plan/` only
  and commits it with the message from `plan_commit_template` (default `chore(plan): close {id}`)
  and the task's trailer line, so the merge carries the task's state. The repository's hooks run
  as usual. If the commit fails, the store change stands and the exit code is 1 with `E_GIT`,
  `details.git_output` holding the tail of git's output; on success the JSON gains `plan_commit`.
  Without it, inside a git repository, both warn `plan-uncommitted` (in `data.warnings`, exit 0)
  when `git status` lists changes under `.plan/`, so the store's state is not left behind when
  the branch merges. A `.plan/` that git ignores gives no warning.
- **`--fold-plan`** on `tp done` makes a finished task one commit, with no plan commit beside it:
  after the store changes, it stages `.plan/` and amends HEAD, the task's work commit, with its
  message unchanged (`git commit --amend --no-edit`); the JSON gains `folded_into`, the amended
  commit. Because it rewrites HEAD, it checks first, before the verify command runs, and refuses
  with `E_USAGE` and the reason, changing nothing, unless the store is in a git repository that
  does not ignore `.plan/`, HEAD's message carries the task's trailer (`Task: T-0012`), HEAD is on
  no remote-tracking ref and not reachable from `main_ref`, and nothing is staged. It cannot be
  combined with `--commit`, `--commit-head` or `--commit-plan`, and a milestone or a checkpoint,
  which has no work commit, keeps `--commit-plan`. The task's `commit` stays empty, since a commit
  cannot hold its own id: `tp show` finds it through the trailer (below). If the amend fails, a
  hook for instance, the task stays done, `.plan/` stays staged, and the command exits 0 with the
  warning `plan-uncommitted` saying why; fix the cause and run `git commit --amend --no-edit`.
- **`tp preflight`** runs the preconditions and reports each `{name, ok, detail}`: `git-repo`;
  `clean-tree`, clean outside `.plan/`; `not-main`, HEAD not on `main_ref` (unless
  `preflight_allow_main = true`); then the project's own commands, `preflight = ["docker info"]`,
  run through the verify shell with the verify timeout, their output kept as `verify_output` says
  (`output`, or `output_file` in `.plan/.verify/`). Any failure is `E_PREFLIGHT`, exit 1, with every
  check in `details.checks`.

`preflight_on_start = true` makes `tp start` run the preflight first; with `--branch`, the
clean-tree check runs, then the branch is made, then the rest. In templates, `{id}`, `{slug}`,
`{title}` and `{type}` are replaced. `{type}` needs tp 0.3.2: an older one leaves it as written, so
a project using it sets `min_tp_version = "0.3.2"`.

## Commits after a squash merge

`tp done --commit-head` records HEAD. In a project that squashes or rebases each branch into
`main`, that SHA never reaches `main`, and `.plan/` cannot be corrected after the merge. So the
commit that finishes a task carries a trailer naming it, and tp finds the commit again when asked:

```bash
git commit -m "feat(auth): add sessions" -m "$(tp --no-json trailer T-0012)"   # Task: T-0012
tp done T-0012 --commit-head        # also records `branch`, the branch checked out
tp show T-0012                      # merged_in: where the work landed on main_ref
tp check --commits                  # every done task has a commit on main_ref; exit 1 if not
```

With `--fold-plan` the trailer is all there is: the work commit is amended to carry `.plan/` too,
so the task records no `commit`, and `merged_in` finds the work through the trailer alone:

```bash
git commit -m "feat(auth): add sessions" -m "$(tp --no-json trailer T-0012)"
tp done T-0012 --fold-plan          # HEAD now holds the work and .plan/; JSON: folded_into
```

`merged_in` lists the commits on `main_ref`'s first-parent line that hold the task's work: a stored
`commit` reachable from `main_ref`, as stored, then, for each commit whose message has a
`Task: T-0012` line, the main-line commit that brought it in. That is the commit itself when it
was made on `main_ref`, and the merge when it arrived on a branch, as a squashed commit merged
with `--no-ff` does, whose merge commit usually carries only the subject. Nothing is written to the
store: `tp show` and task export look it up in git each time, and outside a git repository they
leave `merged_in` out. `tp check --commits` covers done tasks, bugs and chores; milestones and
checkpoints have no commit of their own.

## Merging plans

Two branches that both changed the plan merge through `tp merge-file`, a git merge driver, rather
than git's text merge, which conflicts on any two branches that each added a task. Inside a git
repository every form of `tp init` installs it, and running it again changes nothing:

```text
.plan/tasks.jsonl  merge=tp-tasks          # appended to the repository's .gitattributes
.plan/events.jsonl merge=tp-events
merge.tp-tasks.driver = tp merge-file tasks %O %A %B     # set in the clone's .git/config
merge.tp-events.driver = tp merge-file events %O %A %B
```

`.gitattributes` is committed; the git configuration is not, so every clone runs `tp init` once.
Until it does, its merges of `.plan/` fall back to text and conflict, and `tp check` (a
`merge-driver-missing` warning, exit 0) and the session brief say so. The JSON of `tp init` lists
what it did under `merge_driver`. Outside a git repository it does nothing. Git runs the `tp` it
finds on `PATH`, so the host that merges needs 0.10.0 or later installed.

What the driver does:

- **`events.jsonl`**: the union of both sides' lines, without duplicates, in timestamp order. It
  never conflicts.
- **`tasks.jsonl`**, task by task and field by field against the common ancestor. A field changed
  on one side takes that side's value. A list both sides added to (`notes`, `questions`, `files`,
  `tags`, `refs`, `acceptance`, `depends_on`, `docs` and the like) keeps the ancestor's items both
  sides kept, then ours, then theirs, once each; an item either side removed stays removed, and
  two questions asked under one number are numbered apart. Any other field changed differently on
  both sides takes the value of the side whose `updated_at` is later, and a note on the task
  records the value set aside, so no change is lost without a trace. Fields this `tp` does not
  know are merged too. A result that is not a valid task stops the merge.
- **The same id added on both sides with different content** is a collision: the driver exits 1,
  leaves the file as it was, and git reports a conflict. Its error, `E_CONFLICT`, lists the ids
  and names the fix, `tp renumber ID` on the incoming branch:

```bash
git merge --abort                        # back out of the merge
git switch feat/sessions                 # the incoming branch
tp renumber T-0092                       # give its task the next free id
git commit -am "chore(plan): renumber T-0092"
git switch main && git merge feat/sessions   # merge again
```

`tp renumber ID` gives a task the next free id of its prefix and rewrites every reference to it in
the store: other tasks' `parent`, `depends_on` and `replaced_by`, a parked task's origin, the docs
that link it, its verify output file, and the task's own events. A note on the task records the
old id. Before it picks the id it reads the ids on every local and remote-tracking branch, so it
skips one another clone has already used. Commit trailers already written keep the old id, and a
`waits_on` in another project that names it must be changed in that project. JSON: the
acknowledgement under the new id, with `was`, the old id; `rewritten`, the tasks whose references
changed; `docs`, the docs relinked; and `events`, how many events now name the new id.

`tp merge-file tasks|events BASE OURS THEIRS` is the command git runs, with the three versions'
paths. It needs no store. Run by hand, it writes the merge over `OURS` and reports, in JSON,
`file`, `path`, `lines` and `decided`, the ids of the tasks whose fields it chose between.

After a merge, `tp check` checks the merged store like any other, and reports a dangling
dependency or a cycle the two sides made together.
