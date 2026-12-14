# Parked work — off the critical path: Design

Dec 7, 2026 · @owner · 0.8.0

## Why

Some work is worth writing down but is not on any milestone's critical path: an idea for later,
or a nice-to-have such as a paperkey printout of the secret keys. Today it has nowhere to go.
Left as `todo` under its milestone, it stops that milestone from closing (`E_CHILDREN_OPEN`) and
counts against percent done. Filed in the Inbox, it is still handed out by `tp next` and still
counted. Tagged, it changes nothing, because every query would have to learn to skip the tag.

**Parked** means *triaged, and deliberately not now*: never handed out, never counted, never in
the way of a milestone, and brought back with one command.

**Non-goals:** parking a milestone or a checkpoint; a trigger that unparks on a date or an event;
following `waits_on` entries in other projects that name a parked task.

## Inbox or parked

The two answer different questions, and both stay.

| | Inbox | Parked |
|---|---|---|
| Means | not placed yet; still to do | placed; decided not now |
| `tp next` hands it out | yes | never |
| Counts toward percent done | yes | no |
| Leaves by | `tp edit ID --parent M-ID` or `tp reconcile` | `tp unpark ID` |

Capture something that must happen but has no milestone yet in the Inbox. Capture something that
may never happen, or not until some later piece of work, as parked: `tp add "..." --park`, or
`tp park ID --reason "..."` for a task that already exists.

## Approaches

1. **A `parked` record on the task, and a Parked holding milestone** — chosen.
2. **A new `parked` status.** Rejected: an older `tp` validates `status` against its own enum and
   would fail to *read* the store, which breaks the promise in `compat.py` that a store a newer
   `tp` wrote stays readable. A record is an unknown field to an older `tp`, which keeps it.
3. **Keep the parked task under its milestone.** Rejected: its milestone would then close with an
   open child, or the close rule would need an exception; and parked work would be scattered over
   the tree instead of in one list to look through.
4. **A tag.** Rejected: see *Why*.

## Design

**`parked` (task field):** `Parked | None`, sparse. `Parked` holds `ts`, `reason` (may be `None`
for a task added parked) and `from_parent`, the milestone it came from (may be `None`). A parked
task's `status` is always `todo`. `is_parked(task)` is the one test everything uses. It is a
registered data feature, `parked` (introduced 0.8.0): while any task is parked, an older `tp` reads
the store and refuses to write to it.

**The Parked milestone:** the open milestone tagged `parked`, titled `Parked`, created on first use
like the Inbox (`find_parked`, `ensure_parked`; the lowest id wins, and `tp check` warns
`duplicate-parked` for any other). Every parked task's parent is it. It is never closed: its
children stay `todo`, so `tp done` refuses it. It needs no verify command. It is left out of the
milestone count.

**The rule:** an open task that is not parked never depends on a parked one. A parked task may
depend on anything. Every write keeps the rule, and `tp check` reports a break as the problem
`parked-dependency` (a hand edit is the only way to make one).

**`tp park ID --reason R [--with-dependents]`:**

1. `ID` must be a task, bug or chore, open, and not parked: else `E_TRANSITION`, naming why. A
   checkpoint is a person's gate and is cancelled, not parked; a milestone is never parked.
2. Its open dependents that are not parked must be dealt with first. Without `--with-dependents`,
   refuse with `E_VALIDATION`, `details.dependents`, and a hint per dependent:
   `tp edit T-0017 --rm-dep T-0016`, or pass `--with-dependents`.
3. With `--with-dependents`, park every open dependent too, transitively. Each must be parkable by
   step 1, else nothing is written.
4. Each parked task: status `todo`, `blocked_reason` and `needs_decision` cleared, `parked` set
   with `from_parent` its current parent, parent the Parked milestone, a note `parked: R` (a
   dependent's says `parked with T-0016: R`). A `park` event each.
5. JSON: the task, plus `parked_dependents: [ids]`.

**`tp unpark ID [--parent M-ID | --inbox] [--with-dependencies]`:**

1. `ID` must be parked: else `E_TRANSITION`.
2. Its parent becomes `--parent`, the Inbox for `--inbox`, else `from_parent` while that is an
   open milestone. When none of those applies and `require_parent` is not `off`, refuse with
   `E_VALIDATION` and the open milestones (as `orphan_refusal` does); under `off` the parent is
   cleared.
3. A dependency that is parked would break the rule. Without `--with-dependencies`, refuse with
   `E_VALIDATION` and `details.dependencies`, hinting `tp unpark DEP` first or
   `tp edit ID --rm-dep DEP`. With it, unpark those too, transitively; each goes back to its own
   `from_parent` by step 2, and only `ID` takes `--parent` or `--inbox`.
4. Each: `parked` cleared, a note `unparked`, an `unpark` event. JSON: the task, plus
   `unparked_dependencies: [ids]`.

**Other commands on a parked task:**

- `tp start`, `tp done`, `tp block`, `tp unblock`: `E_TRANSITION`, hint `tp unpark ID`.
- `tp cancel`: allowed (a parked idea dropped for good); `parked` is cleared, and the task stays
  under the Parked milestone as a cancelled child.
- `tp edit --parent`: refused, hint `tp unpark ID --parent M-ID`. Other edits are allowed.
- `tp add --dep P` and `tp edit --add-dep P`, for a parked `P` on a task that is not parked:
  `E_VALIDATION`, hint `tp unpark P` first. `tp add --park --dep P` is allowed.
- `tp add --park` (and `park: true` in a bulk file): created parked, under the Parked milestone,
  with `--parent` remembered as `from_parent`. `--park` with `--inbox` is `E_USAGE`. Exempt from
  `require_parent`, since the Parked milestone places it.
- `tp reopen` of a task depending on parked work: `E_VALIDATION`, as `tp add --dep`. `park`
  looks only at open dependents, so a closed one may still name the parked task.
- `tp cancel --replaced-by P` for a parked `P`: `E_USAGE`; open dependents would move onto it.

**The Parked milestone** holds parked work and nothing else. `tp add --parent` and
`tp edit --parent` refuse it for a task that is not parked (hint `tp park`). It is never offered
as a milestone choice, nor in the `tp reconcile` worksheet, and nothing may depend on it (`tp check`
reports `parked-dependency`). It is never started, blocked or closed (`E_TRANSITION`); it may be
cancelled only once it holds no open work.

**What reads it:**

- `transitions.is_ready`: never ready. `tp next` never returns one.
- `taskstate.State.parked`: the state after `done` and `cancelled`, before everything else. It is
  in no frontier bucket; the frontier walk skips it as it skips a closed task.
- `progress`: not work, so in no figure; `Progress.parked` counts them, as `cancelled` does
  (docs/spec-progress.md). The Parked milestone is not in `milestones`.
- `tp status`: a `parked: N` line when N > 0, and `parked: [ids]` in its JSON. `tp mine`: never
  lists one, not even as coming up; nor does it count one among what a task frees.
- A parked task of the owner's needs no `### Steps` yet: `no-steps` waits until it is unparked,
  when the steps are written against that day's documentation.
- The Parked milestone itself is never ready (`tp next` never offers it, even when empty), and its
  state is `parked`.
- `tp list --parked` shows only parked tasks; `--status` matches the stored status. The Status
  column reads `parked`. `tp show` adds a Parked row: when, why, and where from.
- `tp tree` and the TUI: the Parked milestone last, its rows dimmed with state `parked`, its health
  line `N parked`. The TUI folds it on opening; its rows show under `remaining` and `all`, never
  under `yours`, `agents` or `blocked`, and `]` and `[` never stop on one.
- Markdown export: a Parked section after the milestones.
- The TUI detail pane: the Parked milestone's state reads `parked`, its children `N parked`.
- `tp unlock`: a parked task is a `parked` leaf, never `stuck`.

**`tp reconcile`:** a move may target `parked`, which parks the orphan with the reason
`parked during reconcile`, by the rules above (an orphan with open dependents is refused).

## Left to the builder

Module layout (a `parking.py` for the rules and the commands' logic, kept apart from
`lifecycle.py`); exact wording; tests following the existing suites.
