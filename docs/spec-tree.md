# Tree, focus and owner — seeing where a project stands: Implementation Spec

Nov 30, 2026 · @owner · next release (combined, see below) · piece 3 of 4

Pieces 1 (steps for a person, `docs/spec-person-steps.md`) and 2 (cancelled dependencies,
`docs/spec-cancelled-deps.md`) are merged. Piece 4, the TUI, gets its own spec and builds on the
data this one adds. All four ship as one release; this piece bumps no version.

## 1. Overview & goals

Projects using `tp` accumulate tasks faster than they close them. In devbox on
2026-11-30: 54 tasks, 11 milestones, one done, the rest at 2/8, 1/5, 0/4 and so on; 17 tasks
`blocked`, most of them "Operator:" or "Decide:" tasks that are not blocked at all but waiting for
the owner. Nothing in `tp` shows which milestones are moving, which have stalled, how much each
has grown, or who each is waiting on.

This spec adds a **view**, not a rule. The owner wants to see where things stand and choose what to
drive to completion; neither the owner nor the agent is restricted by it.

### Goals

1. `tp tree`: every milestone with its tasks and the checkpoints that gate it, each line saying
   what state the task is in and who holds it, each milestone with a health line. Terminal first.
2. `tp tree --json`: the same structure for an agent, and later for a TUI and an HTML page.
3. `focus`: the owner marks the milestones being driven to completion. Focus is shown — first in
   the tree, in the session brief — and, within a priority, `tp next` offers its work first.
4. `owner`: who has to do a task, `agent` or `human`, so the owner's own work stops masquerading
   as `blocked`.
5. Scope growth: how many tasks a focused milestone has gained since it was focused.
6. `tp mine`: everything waiting on the owner, across one project or all of them, the ones they
   can act on now first, ranked by how much work each frees.
7. A refusal over unfinished dependencies says what the whole chain is waiting on, and who holds
   each piece — so `tp approve C-0006` never again answers just "depends on unfinished T-0040".

**Non-goals (this spec):** any limit on what can be started — `tp next` orders focused work first
within a priority, but never refuses other work; markdown export of the tree (`tp export tree`); an
HTML page; `--all-projects` for the tree; the TUI (piece 4); named people or agent roles as owners.
Each is a follow-up (section 9) and nothing here should make it harder. Every structure this spec
adds — the tree, a task's state, the queue — is built once as dataclasses and is what the TUI will
read.

**Anti-goal:** a view that needs reading glasses. If the tree for a 54-task store does not fit a
normal terminal's height with done work folded away, it has failed even if every field is right.

## 2. Data

### `owner` (task field)

`owner: "agent" | "human" | null`. Absent means `agent`; only `human` is ever written in practice,
but `agent` is accepted so a value can be set back explicitly. Validated by the model (a typo is a
schema error, not a silent new owner). A checkpoint is always the owner's, so `--owner` on a
checkpoint is refused (`E_USAGE`, "a checkpoint is always the owner's; --owner is for other
kinds"), and the stored field never appears on one. Every view that reports an owner — the tree,
`tp mine`, `tp list --owner human` — uses the **effective owner**: `human` for a checkpoint, else
the stored value, else `agent`. The `owner` store feature counts stored values only.

Set with `tp add --owner human`, `owner:` in `tp add --from-file`, `tp edit ID --owner human`,
`tp edit ID --owner agent`. `tp list --owner human` filters. `tp show` and task export show it when
`human`. The agent may set it — marking a task it discovers as the owner's is exactly what it
should do — so no terminal rule and no deny rule.

**A human-owned task is not ready.** `transitions.is_ready` returns False for `owner == "human"`,
beside the checkpoint rule. Without this, `tp next` would hand the owner's tasks to the agent, and
the Stop hook — which blocks while ready tasks remain — would refuse to let Claude stop on a store
whose only open work is the owner's. Consequences, all following from `is_ready`:

- `tp next` never returns one; exiting 3, it names them in `details.human_owned`, beside
  `awaiting_approval` and `needs_decision`.
- The Stop hook treats them as it treats checkpoints: not remaining work, and named in its message.
- `tp status` lists them in `human_owned` (JSON) and a "yours" count (text).
- The SessionStart brief lists open ones under "### Yours" (see section 5).
- A human-owned task can still be started and closed by anyone. When one is `doing`, it is the
  owner's work in progress, not the agent's: the Stop hook does not count it as remaining, and the
  SessionStart brief lists it under "Yours" (marked doing), not under "Doing".
- A human-owned task is still a dependency like any other: tasks depending on it wait for it.
- The `no-steps` warning (piece 1, `person_steps.needs_steps`) applies to an open human-owned task
  as it does to an open checkpoint.

Because older `tp` would treat such a task as ready and hand it out, `owner` is a rule held in
data: the first write of `owner: "human"` registers the store feature `owner` in
`config.toml`'s `features` line, and removing the last one removes it (section 6). Writing
`owner: "agent"` writes nothing — it is the default, and dropped as empty like other sparse fields.

### `focus` (milestone field)

`focus: true`, on milestones only, absent otherwise. Several milestones may be focused at once.

- `tp focus M-0002 [M-0003 ...]` sets it; `tp unfocus M-0002` clears it; `tp unfocus --all`
  clears every one. Each writes a `focus` / `unfocus` event, as any edit does.
- Focusing an already focused milestone is a no-op: no event, so the scope baseline is kept. To
  restart the `+N since` count on purpose, `tp unfocus` then `tp focus`.
- Focusing a task, bug, chore or checkpoint: `E_USAGE`, "focus is for milestones; M-0002's parent
  is the milestone to focus". Focusing a closed milestone: `E_TRANSITION`.
- Closing a milestone (`tp done`, `tp cancel`) clears `focus` in the same write; reopening does
  not restore it.
- Beyond the views, focus changes only the order of ready tasks: within a priority, the focused
  milestone and its children come first (`queries.ready_tasks`), so `tp next`, `tp status`'s
  `next` and the `next` that `tp done` prints offer them first. It limits nothing, so it registers
  no feature; older `tp` keeps it as an unknown field on every rewrite and orders as before.

It lives on the milestone rather than in `config.toml` for two reasons: a new setting would make
every older `tp` refuse the store (settings are strict), and the event log then records when
focus began, which scope growth needs.

### Scope growth

For a focused milestone, from `events.jsonl`:

- `focused_at`: the time of the latest `focus` event for the milestone.
- Counted over the milestone's parented children, checkpoints included; checkpoints that only
  depend on the milestone are not part of its scope.
- `at_focus`: its children (not cancelled) at `focused_at` — reconstructed from the events up to
  that time, not from today's tasks, so a task moved out since still counts as having been there.
- `added_since`: tasks that became its children after `focused_at` — added with `--parent`, or
  moved in with `tp edit --parent` — and are still its children.

Shown as `scope 8 at focus · +3 since 2026-11-30`. Not shown for unfocused milestones. A store
whose events do not reach back to `focused_at` (hand-edited, say) shows `scope unknown`; it is a
display, not a check.

## 3. `tp tree`

### What it shows

Milestones, focused ones first, then the rest by id; then a `(no milestone)` group for tasks with
no parent. Under each milestone:

1. **Health line**: progress bar and `done/total`, then `agent: N ready · N doing · N waiting`,
   `you: N`, `blocked: N`, and for a focused milestone the scope line. Every count comes from the
   one `state` each task has (next section), so the buckets never overlap and
   `ready + doing + waiting + human + blocked` equals the open children: `waiting` takes the
   `waiting` and `held` states, `you` takes `needs_decision`, `awaiting_approval` and `human`,
   and `blocked` takes `blocked` and `stuck`.
2. **Children** by priority then id, one line each: glyph, id, title (cut to fit the width with
   `…`), state label, and `you` for the three "you" states.
3. **Gates**: checkpoints that gate the milestone, after the children, labelled `gate`. Two kinds:
   - a checkpoint **parented** to the milestone is one of its children: it counts in progress,
     health and scope like any child, and is only *displayed* in the gates section rather than
     among the other children;
   - a checkpoint that **depends on** the milestone comes after it: shown under it as a gate for
     visibility, counted in none of its numbers. A checkpoint that depends on several milestones
     appears under each.

**Progress** is over parented children, checkpoints included, cancelled excluded from both sides,
and parked excluded too (`parked` counts them; docs/spec-parked.md). The Parked milestone is listed
last.

**Folding, so the default fits a terminal** (the anti-goal): a focused milestone is shown in full;
an unfocused or closed milestone shows only its heading and health line. When nothing is focused,
every milestone is folded the same way — the overview is then about two lines per milestone. Done
and cancelled children of a shown milestone fold into one line, `✓ 4 done · 1 cancelled`.
`--all` expands every milestone; `--done` expands the done lines; `--focus` shows only focused
milestones; `ID` as an argument (`tp tree M-0002`) shows that one milestone in full. The
`(no milestone)` group folds like an unfocused milestone.

### State labels

One per task, the first that applies:

| Label | When |
| --- | --- |
| `done` / `cancelled` | closed |
| `needs decision` | blocked with `needs_decision` |
| `blocked: <reason>` | blocked otherwise |
| `stuck: T-0016 cancelled` | open, with a cancelled dependency (state `stuck`; piece 2's `cancelled-dependency`) |
| `yours · doing` | human-owned and doing (state `human`) |
| `doing` | doing |
| `awaiting approval` | a checkpoint whose dependencies are done |
| `waits on T-0005, T-0006` | open dependencies (in or out of the milestone), cut after three |
| `waits on api:T-0012` | held by `waits_on` another project |
| `yours` | human-owned and otherwise ready (state `human`) |
| `ready` | ready |

A human-owned task that is blocked or waiting is shown as blocked or waiting: what it waits on is
the more useful fact, and it moves to `yours` once that clears. The state `human` — and nothing
else — is what `tp status`'s `human_owned`, `tp next`'s `details.human_owned` and the brief's
"Yours" list report, so all four views agree.

A milestone has no row: it is a heading in the tree, never a child line. A checkpoint whose
dependencies are still open is `waiting`, like any task.

A stuck task is the agent's to fix, not the owner's: its line carries the `tp edit` fix from
`replacing.fix_text`, and it counts in the `blocked` bucket.

A dependency is a link in a label, never nesting: the structure is milestone → task, as the store
has it, and a task appears once.

### Sketch

```text
M-0002 M5f: Agent workbench guardrails  ★ focus
  ██░░░░░░ 2/8 · agent: 3 ready · 1 waiting · you: 2 · scope 8 at focus · +0 since 2026-11-30
  ✓ 2 done
  ○ T-0005 SSH through a forwarded agent in VS Code and CLI…   ready
  ○ T-0006 op through a service-account token…                 ready
  ○ T-0008 Claude Code bypass mode by default…                 ready
  ○ T-0007 Record what a full workbench protects…              waits on T-0005, T-0006
  ◇ T-0009 Decide: does a workbench need Docker inside it?     needs decision      you
  ◇ T-0010 Operator: in-workbench agent checks…                yours               you
  ◆ C-0003 Review M5f                                          gate
M-0003 M5e: Zero to Hero developer workstation
  █░░░░░░░ 1/5 · agent: 2 ready · 1 waiting · you: 1
  …
```

Colour through rich, as the rest of the CLI does, and none when stdout is not a terminal; glyphs
fall back to ASCII (`[x] [ ] [?] [G]`) where the terminal encoding cannot show them. Exact glyphs,
colours and column widths are the builder's.

### JSON

`{"ok": true, "data": {"milestones": [...], "unparented": [...]}}`, every list in display order and
nothing folded — `--done` and `--focus` filter, folding is text-only.

```json
{
  "id": "M-0002", "title": "...", "status": "todo", "focus": true,
  "progress": {"done": 2, "total": 8, "cancelled": 0, "parked": 0},
  "health": {"ready": 3, "doing": 0, "waiting": 1, "human": 2, "blocked": 0},
  "scope": {"focused_at": "2026-11-30T10:00:00Z", "at_focus": 8, "added_since": 0},
  "children": [{"id": "T-0005", "kind": "task", "title": "...", "status": "todo",
                "priority": 1, "owner": "agent", "state": "ready",
                "waits_on": [], "blocked_reason": null}],
  "gates": [{"id": "C-0003", "...": "..."}]
}
```

`state` is one of
`done cancelled doing needs_decision blocked stuck awaiting_approval waiting held human ready`, the
table above in machine form; `waits_on` lists the open dependency and cross-project ids behind
`waiting` / `held`. `scope` is null for an unfocused milestone, and
`{"focused_at": ..., "at_focus": null, "added_since": null}` when unknown. `owner` is always
present, `agent` when absent from the task.

## 4. `tp mine`

The owner's queue: one list of what waits on them.

**Who is in it.** Every open task whose state is one of the three "you" states — `human`
(human-owned, ready or doing), `awaiting_approval` (a checkpoint whose dependencies are done),
`needs_decision` (blocked on open questions) — is **actionable now**. Every other open checkpoint
or human-owned task is **coming up**: it is the owner's, but waits on something first. The
agent's own work never appears.

**Order.** Actionable first, then coming up. Within each, by **frees**, most first: the number of
distinct open tasks that cannot become ready until this one closes — its open dependents,
transitively through `depends_on`, plus the milestone it belongs to and everything waiting on
that milestone. Ties by priority, then id. Frees is what makes "do C-0003 first" obvious: it gates
T-0040, which gates the rest of the milestone.

**Frees** is the full closure: following "depends on this" and "is a child of this milestone"
edges repeatedly — a dependent's milestone, that milestone's dependents, and so on — counting each
open task once. It is counted within the item's own store; a task in another project waiting on it
through `waits_on` is not counted (a cross-store graph is a follow-up).

**Each line:** id, title, what to do (`approve`, `answer`, `do`), frees, the milestone, and for
coming-up items what they wait on — the **frontier** (section 5), showing each non-empty bucket. A
coming-up item that is itself `blocked` or `stuck` shows that label (with the stuck fix) instead,
and its frontier may be empty.
When the task's description has the runbook's `**Time:**` line (piece 1), its value is shown.

```text
Yours now
  C-0003  H1 Owner: the server is ready         approve   frees 9   M-0003
  C-0004  H2 Owner: the internal CA is live     approve   frees 9   M-0003
  T-0009  Decide: Docker inside a workbench?    answer    frees 1   M-0002   ~5 min
Coming up
  C-0007  H5 Owner: test clients sign in        waits on T-0041 (agent)
  C-0009  H7 Owner: the auth service is up for webapp  waits on C-0007, C-0008 (yours) · T-0031 (agent)
```

**Options:** `--all-projects` (and `--group G`) gives one queue across the registry, each id
qualified with its project (`board.open_projects`; a project that cannot be read is a row with its
error, as on the board) — the TUI's home screen reads this; `--now` shows only actionable items.
`--json`:
`{"now": [item...], "coming_up": [item...], "projects": [...]}`, an item
`{"id", "project", "title", "kind", "owner", "state", "action", "frees", "milestone", "time",
"frontier"}`, `frontier` the same five-bucket object as `details.frontier` in section 5; `project`
is null without `--all-projects`, and `action` is null for a coming-up item. With
`--all-projects` each store's queue is built on its own and the lists are merged, then sorted as
above; nothing follows a wait into another store — a held task stops the walk as `held`, naming
the qualified id it waits on.

## 5. What a refusal is waiting on

When `tp start`, `tp done` or `tp approve` refuses with `E_DEPS_NOT_DONE`, the message names the
direct pending dependencies as today, and the hint names the **frontier**: walking open
dependencies transitively from each pending one, the open tasks that have no open dependencies of
their own — where work can actually happen now. Each is labelled by who holds it:

```text
Error: C-0006 depends on unfinished T-0040
Hint: T-0040 waits on C-0003, C-0004, C-0005 (yours, ready now) and T-0038, T-0042 (agent)
```

**The walk.** Start from each pending dependency; visit each task once. At each task, take its one
state (section 3):

- `waiting` — a task or checkpoint with open dependencies — is passed through: walk on to its open
  dependencies (a cancelled one is not walked into; it makes the task `stuck` instead).
- A **milestone** with open children is passed through to its open children and its own open
  dependencies. A milestone with every child closed is `ready` for `tp done` and counts as agent.
- Every other state **stops** the walk and puts the task in a bucket — even when it also has open
  dependencies, since its own state is what someone acts on first:
  - yours: `human`, `awaiting_approval`, `needs_decision`;
  - agent: `ready`, `doing`;
  - `blocked`, `stuck` (with piece 2's fix, which already leads the hint), and `held` by another
    project (named by the qualified id it waits on).

So a refusal hint and `tp mine` always agree: a `needs_decision` task is "yours" in both, whatever
it depends on.

`details.frontier` is `{"yours": [ids], "agent": [ids], "blocked": [ids], "stuck": [ids],
"held": [ids]}`. The walk is iterative and visits each task once, so a long or wide chain cannot
hit the recursion limit or repeat itself. Piece 2's cancelled-dependency hint stays first when a
direct dependency is cancelled; the frontier follows it. `tp mine` uses the same frontier.

## 6. Modules

Following the one-responsibility rule:

- `taskstate.py` — the one `state` of a task (section 3's table), and the frontier walk; used by
  the tree, `tp mine`, the refusal hints, `tp status` and the brief, so they can never disagree.
- `frees.py` — the frees count.
- `tree.py` — builds the tree as dataclasses from `{id: Task}`, the events and `held`; no
  rendering, no disk. The JSON is these dataclasses serialised.
- `queue.py` — `tp mine`'s items, for one store or several.
- `scope.py` — scope growth from events.
- `render/tree.py` — the rich rendering.
- `commands/tree.py` — `tree`; `commands/focus.py` — `focus` / `unfocus`; `commands/mine.py` —
  `mine`; `render/queue.py` — its rendering.
- `models.py`, `transitions.py`, `queries.py`, `hooks.py`, `features.py`, `commands/add.py`,
  `commands/edit.py`, `commands/query.py` — `owner` and `focus` as described.

Health counts reuse `transitions` and `queries` (readiness, awaiting approval, needs decision) so
the tree can never disagree with `tp next` or `tp status`.

## 7. Claude Code integration

The SessionStart brief gains, after the summary line:

```text
### Focus
- M-0002 M5f: Agent workbench guardrails (2/8) · agent ready 3 · yours 2 · +0 since focus
```

and, beside "Needs a decision" and "Awaiting approval":

```text
### Yours
- T-0010 Operator: in-workbench agent checks… (M-0002)
The owner does these; do not start them unless asked.
```

Both are omitted when empty and both count against `brief_max_chars` like the rest. The skill and
CLAUDE.md snippet in `assets/` mention `tp tree`, `tp mine`, `owner` (mark a task the owner must do
`--owner human`, and write it with piece 1's steps), and that focus is the owner's signal of what
they want finished — `tp next` offers its work first within a priority, and it limits nothing.

## 8. Compatibility

| Uses | Needs | Why |
| --- | --- | --- |
| `focus` (next release) | 0.2.0 | older versions keep it as an unknown field; it only orders `tp next` |
| `owner: "human"` (next release) | the next release to write | registers `features = ["owner"]`; 0.3.0–0.4.0 refuse writes with `E_STORE_FEATURE`, 0.2.0 refuses the key |

A store using neither is written exactly as 0.4.0 writes it. `tp features` lists both; README's
compatibility table gains these rows, beside piece 2's `replaced_by` (informational, kept by older
versions). The version bump is done once, for the combined release, not in this piece.

## 9. Follow-ups (out of scope)

- `tp export tree` — the same tree as markdown, from the same `tree.py` dataclasses.
- An HTML page, likely across `--all-projects`.
- `tp tree --all-projects`, reusing `board.open_projects`.
- Piece 4: the TUI over every registered project (python-tui skill), with `tp open`; its own spec.
  Every TUI action has a CLI command (owner's rule: the TUI never does what the CLI cannot).
- Owners beyond `agent` / `human`: named people or agent roles.
- Converting devbox's "Operator:" and "Decide:" tasks from `blocked` to
  `owner: human` once 0.5.0 is installed there — a handful of `tp edit` and `tp unblock` calls.

## 10. Left to the builder

Glyphs, colours, widths and the ASCII fallback; how the progress bar is drawn; the order of fields
in the JSON beyond what is shown; how `at_focus` is reconstructed from events, provided it uses
only events at or before `focused_at`; how the `**Time:**` value is parsed (a missing or odd one is
simply not shown); test layout, following the existing suites.
