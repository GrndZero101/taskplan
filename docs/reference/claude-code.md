# Claude Code integration

What `tp init --claude` sets up, and upgrading a project to 0.10.0.

## Claude Code integration

`tp init --claude` writes or merges, never overwriting without `--force`:

- **`CLAUDE.md`** — a task-tracking snippet between `<!-- taskplan:begin -->` markers. It teaches
  the loop: resume the `doing` task the session brief names, else `tp next --start --brief`; then
  `tp verify ID` until it passes, a commit with the trailer, `tp done ID --fold-plan`, and on from
  `next`.
- **`.claude/skills/taskplan/`** — the skill, a directory. `SKILL.md` is the core every session
  reads, at most 6,000 characters: the loop, the exit codes, the rules never to break, block or
  retry, and an index of the references. `reference/planning.md`, `owner.md`, `reconcile.md`,
  `gates.md`, `projects.md`, `git.md` and `commands.md` hold the rest, each read when its moment
  comes, and an error whose fix one describes names it in its hint. tp owns this directory:
  `--force` and `--refresh` delete a file in it that the installed tp does not ship, and touch
  nothing outside it. `tests/test_skill_budget.py` holds the core to its size.
- **`.claude/settings.json`** — `TP_JSON=1`, `TP_ACTOR=claude`, the `Bash(tp *)` permission,
  `Bash(tp approve *)`, `Bash(tp reopen *)`, the two `--allow-path` rules and
  `Bash(tp unblock * --reset-rounds*)` in `permissions.deny`, each also in its `tp task` form
  (`Bash(tp task approve *)` and so on), and in a form for a global option placed before the verb
  (`Bash(tp -* approve *)`, `Bash(tp -* edit * --allow-path*)`, ...) and for `--allow-path=PATH`;
  and two exec-form hooks.
  `tp hook session-start` prints a brief of at most 2,000 characters (status, the doing task
  with its acceptance criteria and last notes, the next ready task, blockers, a line naming the
  loop, and a warning when the clone lacks the merge driver) on startup, resume and after
  compaction. `tp hook stop` exits 2 to block a stop while ready or doing tasks remain,
  at most `max_stop_blocks` times in a row (Claude Code caps it at 8 regardless). A checkpoint
  awaiting approval is not remaining work: the stop is allowed, and a `systemMessage` names it.
- **`scripts/tp-loop.sh`** — the outer loop: one fresh `claude -p` session per task, each told to
  run the loop above once, until `tp next` finds nothing, then `tp export plan -o PLAN.md`. It
  reads only `tp next`'s exit code and error code, so the lean output does not affect it.

The single-session alternative is `claude --autocompact 300k` with the same files; the
SessionStart hook re-primes after each compaction.

Running `tp init --claude` again adds only what is missing. A hook you removed stays removed, and
your settings and loop script are never overwritten without `--force`.

**When `CLAUDE.md` or `settings.json` is not yours to edit**, because a template owns and replaces
them, or the project has a Stop hook of its own, name other files and leave pieces out:

```bash
tp init --claude --instructions-file .claude/rules/taskplan.md \
    --settings-file .claude/settings.local.json --no-stop-hook --no-loop-script
```

`--instructions-file` writes the snippet there, still between the markers; a new file under
`.claude/rules/` holds the block alone, under a `# Project instructions` heading that keeps a
markdown linter's first-line-heading rule happy and that `--refresh` leaves alone.
`--settings-file` merges the env vars, permissions, deny rules and hooks into that file instead.
`--no-stop-hook` and `--no-loop-script` leave those out. The choices are saved in
`.plan/config.toml` as the `claude_*` settings, so a later `tp init --claude`, `--refresh`
and the SessionStart staleness check use the same files. A choice equal to its default is removed
from the file rather than written. `.claude/settings.local.json` is usually gitignored, so each
clone runs `tp init --claude` once to get it.

**One skill per host.** `tp` is usually installed once per host, so the skill can be too:
`tp init --claude --scope user` writes it to `~/.claude/skills/taskplan/` (under
`$CLAUDE_CONFIG_DIR` when that is set) and deletes the repo's copy, leaving the deletion for you
to commit. Every repo on the host that chose `user` then shares that one copy. Hooks, permissions
and the instructions block stay in each repo. `--scope project`, the default, writes the repo's
copy again and leaves the host's alone. Prefer the flag to `TP_CLAUDE_SKILL_SCOPE`: exported in
a shell profile, the variable overrides every repo's saved choice, so each `tp init --claude`
would move that repo's skill to the host. Keep `project` for a repo used on hosts without your
`tp`, such as cloud sessions or someone else's clone.

**After upgrading `tp`**, run `tp init --claude --refresh`. It updates the two pieces tp owns
outright, the skill (wherever its scope puts it) and the `CLAUDE.md` block, to the installed
version; in a `user`-scope repo, one refresh brings every such repo on the host up to date. It
also adds to the settings file any deny rule this `tp` ships that the file lacks, such as the
`tp task approve *` form of a guarded command, and removes none. Env vars, the permission, hooks
and `scripts/tp-loop.sh` are left as they are, and a settings file that does not exist is not
created. Like every form of `tp init`, it also sets up the merge
driver in a git repository. The SessionStart brief says when the skill, or the block in the
instructions file, differs from the installed one.

## Upgrading to 0.10.0

0.10.0 makes `tp` cheaper for a coding agent to use; it changes no store format, so a store needs
no migration and an older `tp` can still read and write it.
[docs/spec-agent-efficiency.md](../spec-agent-efficiency.md) is the design. What changes for a
caller:

- **A script that parsed a write command's JSON** for a task's fields, such as `description` or
  `notes` from `tp add`, `tp start` or `tp done`, now gets an acknowledgement (see
  [Output and exit codes](output.md#output-and-exit-codes)). Pass `--full`, or set `TP_FULL=1`, to
  get 0.9.0's output back, or read the task with `tp show ID`. A field that is null or empty is now
  left out of every task object, so read optional members with a default.
- **`tp list` lists open tasks only** (`todo`, `doing`, `blocked`), in JSON and in the table. Add
  `--all` for every status, or `--status done` for one; `--full` does not change which tasks are
  picked. Its JSON rows carry `id`, `title`, `kind`, `status`, `parent`, `priority` and `owner`;
  `--full-rows` gives task objects.
- **The loop** the skill and the snippet teach is now `tp next --start --brief` → work →
  `tp verify ID` → commit with the trailer → `tp done ID --fold-plan`. The 0.9.0 steps,
  `tp start ID` and `tp done ID --commit-head --commit-plan`, still work.

To bring an existing project up to date, after upgrading the tool
([Installing it](install.md#installing-it)):

```bash
tp --version                   # 0.10.0 or later
tp init --claude --refresh     # the skill directory and the CLAUDE.md block; also the merge driver
tp check                       # no merge-driver-missing warning now
git add .gitattributes .claude/skills/taskplan CLAUDE.md
git commit -m "chore(tp): refresh the taskplan skill and add the plan merge driver"
```

Add the paths `git status` lists: with the skill in the user scope, or the snippet in another
instructions file, they differ. In a repository without the Claude Code integration, `tp init`
alone sets up the merge driver, and `.gitattributes` is the one file to commit.
`--refresh` leaves `scripts/tp-loop.sh` as it was; it still works, since it reads only
`tp next`'s exit code and error code, but its prompts teach the 0.9.0 loop and name the skill's
"Reconciling the plan" section, which is now `reference/reconcile.md`.
To get the new prompt, delete it and run `tp init --claude`, which writes only the files that are
missing. Other clones pull `.gitattributes` with the commit, but each runs `tp init` once to put
the driver in its own git configuration; until then `tp check` warns `merge-driver-missing`.
