# Reconciling the plan, and parked work

## Reconciling the plan

A project that sets `require_parent = "all"` wants every open task under a milestone. While open
tasks have none (orphans), `tp task next` and `tp task start` refuse with `E_UNRECONCILED` (exit 1,
`details.orphans`), `tp status` names no next task, the session brief says "### Reconcile first",
and the Stop hook blocks. Reconcile then; `--force` does not get past it.

Turning the guard on is a documented setting, one line in `.plan/config.toml`, and fine to add when
the owner asks for it:

```toml
require_parent = "all"
```

1. Run `tp plan reconcile`. Read each orphan's summary and hints, and `tp task show ID` where they
   fall short. A hint counts the milestones of its dependencies, dependents and tasks sharing a ref
   file; one marked closed cannot take a move, but says which finished outcome the orphan follows on
   from.
2. Place each orphan by the outcome it serves, not the files it touches. Prefer an existing open
   milestone. Make a new one when two or more orphans share an outcome no milestone covers, titled
   by that outcome, with the full gate as its verify like any milestone's (see
   reference/planning.md). Use `inbox` only for an item that fits nowhere yet, and `parked` for one
   that is real but not for now (see Parked work). `tp task cancel ID --reason "..."` one that is
   obsolete or done elsewhere.
3. Write the moves file in your scratch directory, never in the repo. Check it with
   `tp plan reconcile --apply FILE --dry-run`, which reports every bad line and writes nothing,
   before you show it to anyone; then apply it, all or nothing:
   `tp plan reconcile --apply FILE --commit-plan`.
4. Tell the owner, in a short list, which milestones were created and what moved where. For a
   placement you are unsure of, `tp question ask ID "..."` and carry on.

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

Never switch `require_parent` off or down to `new`, set the `TP_REQUIRE_PARENT` environment
variable, or otherwise edit `.plan/config.toml`, to get past the guard: turning it on is the only
change to that file that is yours to make, and only when asked.

## Parked work

Some work is worth writing down but is on no milestone's critical path: an idea for later, or a
nice-to-have such as a paperkey printout of the secret keys. **Park it**:
`tp plan park ID --reason "after the first release"`, or `tp task add "..." --park` (`park: true` in
a bulk file). A parked task is never handed out by `tp task next`, counts toward no percent done,
never keeps a milestone from closing, and is never in `tp mine`. It lives under the Parked
milestone, which `tp` creates and never closes; `tp plan unpark ID` brings it back to the milestone
it came from (`--parent M-ID` or `--inbox` to send it elsewhere).

Parked and the Inbox answer different questions. The **Inbox** holds work that must still happen but
has no milestone yet; `tp task next` still hands it out. **Parked** is work looked at and set aside
on purpose. Park what the owner calls "later", "maybe" or "not now"; don't park work just to get a
milestone closed, and never park a task to get around a failing verify.

An open task never depends on a parked one. `tp plan park` refuses while open work depends on the
task (`details.dependents`): remap each with `tp task edit DEP --rm-dep ID`, or pass
`--with-dependents` to park them too. `tp plan unpark` refuses a task with parked dependencies
unless `--with-dependencies` brings them back too. A parked task changes status only by
`tp task cancel`; `tp task start`, `tp task done` and `tp task block` refuse it with the hint
`tp plan unpark ID`. A parked task of the owner's needs no `### Steps` yet: write them when it comes
back. `tp task list --parked` lists them.
