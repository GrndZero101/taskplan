---
name: taskplan
description: How to plan and track work with the `tp` CLI — the loop (`tp task next --start --brief` → work → `tp task verify` → commit → `tp task done --fold-plan`), the JSON contract, the rules never to break, and when to block instead of retrying; references on planning, the owner's tasks, reconciling, gates, other projects and git. Use in a repository with a `.plan/` directory: at the start of every session, after compaction, and whenever you plan, start, finish or get stuck on a task.
---

# Working with `tp`

`tp` is this repo's task and plan store. State lives in `.plan/` and is committed with the code,
so it survives compaction, `/clear` and fresh sessions. Never keep the plan only in context.

## The loop

1. `tp task next --start --brief` claims the highest-priority ready task and prints its brief: the
   task, the doc section each ref names, linked docs and done dependencies. Read it all before
   you begin. Exit 3: nothing is ready and nothing changed; `details` says what waits.
2. Work on that one task. Record decisions and dead ends as you go:
   `tp task note ID "tried X; failed because Y"`, and files you touch:
   `tp task edit ID --add-file src/x.py`. Notes are committed, so they hold no data values: describe
   a result, never paste amounts, account numbers or test output.
3. `tp task verify ID` until it passes. It changes no status.
4. Commit with the task's trailer, so the work can be found after a squash merge:
   `git commit -m "feat(x): ..." -m "$(tp --no-json task trailer ID)"`.
5. `tp task done ID --fold-plan`. It runs verify again and refuses to close the task unless it exits
   0 (exit 2, `E_VERIFY_FAILED`, the output tail in `details`), then amends your commit to carry
   `.plan/`, so the task is one commit. If that commit is already pushed, or `--fold-plan` refuses
   (`E_USAGE` says why), run `tp task done ID --commit-head --commit-plan` instead.
6. Go on from `next` in `tp task done`'s output with `tp task next --start --brief`. When `next` is
   null, `waiting` says what the plan waits on; if only the owner's work is left (checkpoints, their
   tasks, decisions), say what waits on them and stop.

After a restart or compaction, a `doing` task is yours to resume: the session brief, or
`tp status`, names it. Read it again with `tp task brief ID`; never claim a second task.

## Never

- **A checkpoint (`C-0001`) is a person's.** `tp task next` never returns one, `tp task done`
  refuses one, and `tp task approve` is the owner's, run by hand at a terminal. Never close, cancel,
  reopen or route around one. When `awaiting_approval` names checkpoints, the work up to them is
  done: say which wait, then stop.
- **Never `--force` past a refusal**, nor try a flag kept for a person at a terminal
  (`--allow-path`, `--reset-rounds`). Do what the error's `hint` and `details` say, or block.
- **Never edit `.plan/*.jsonl` by hand, nor `.plan/config.toml`** (the one exception, when the
  owner asks, is in reference/reconcile.md).
- **Never weaken a verify command or an acceptance criterion** to get a task closed. When one is
  wrong, fix it (`tp task edit ID --verify "..."`, or `--rm-accept` with `--add-accept`) and say why
  in a note.
- **Never stop to ask the owner.** Proceed on your own recommendation and record the question:
  `tp question ask ID "Which rounding? Proceeding with half up"`.

## JSON contract

With `TP_JSON=1` (which `tp init --claude` sets in the project's Claude Code settings file) or
`--json`, every command prints exactly one object: `{"ok": true, "data": ...}` or
`{"ok": false, "error": {"code", "message", "details"}}`. A command that changes a task prints an
acknowledgement, not the task: `id`, `status`, `title`, and what the command produced (`next`,
`warnings`, `plan_commit`, ...). Read a task with `tp task show ID`.

| Exit | Meaning |
| --- | --- |
| 0 | success |
| 1 | validation or usage error (`E_USAGE`, `E_TRANSITION`, `E_NO_VERIFY`, `E_UNRECONCILED`, ...) |
| 2 | verify gate failed (`E_VERIFY_FAILED`) |
| 3 | nothing to return (`tp task next` with no ready task; `details.awaiting_approval` lists checkpoints waiting for a person) |
| 4 | not found |
| 5 | store locked or corrupt |

A write refused with `E_STORE_FEATURE` or `E_TP_TOO_OLD` means the installed `tp` is older than the
store needs. Reads still work. Stop and tell the owner to upgrade `tp`.

## Block or retry?

- Retry when the failure is yours and you have a new idea: a bug, a missed case, a wrong path.
- After two failed attempts at the same problem, stop:
  `tp task block ID --reason "what is missing and who or what could unblock it"`, then
  `tp task next --start --brief`.
- Block at once on anything outside the repo: missing credentials, a decision only a human can
  make, an external service down.

## References

Each is a file beside this one. Read it when its moment comes, not before.

| Read | Before |
| --- | --- |
| reference/planning.md | adding tasks; writing a verify command, criteria or refs; breaking a spec into tasks; splitting or replacing one |
| reference/owner.md | a task only a person can do; a checkpoint to add; a question you cannot proceed without; a decision; `E_DEPS_NOT_DONE`; focus |
| reference/reconcile.md | `E_UNRECONCILED` or "Reconcile first"; parking work or bringing it back |
| reference/gates.md | `E_PROTECTED_PATH`, `E_SIGNOFF_*`, a task blocked by `max_rounds`, or a verify that cannot run here |
| reference/projects.md | another project's plan, or a task that waits on one |
| reference/git.md | a branch per task; plan commits and `--fold-plan` refusals; merging `.plan/`; `tp store renumber` |
| reference/migrating.md | the brief names old tp command names, or moving a project to the new ones |
| reference/commands.md | any other command, or `--full` |
