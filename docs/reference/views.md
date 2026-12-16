# Tree, focus and the owner's queue

The read-only views of a plan.

## Tree, focus and the owner's queue

Every task has one **state**, the first that applies: `done`, `cancelled`, `needs_decision`,
`blocked`, `stuck` (it depends on a cancelled task), `doing`, `awaiting_approval`, `waiting` (on
open dependencies), `held` (by another project), `human` (the owner's, and ready or doing) or
`ready`. The tree, `tp mine`, `tp status`, `tp next`, the refusal hints and the hooks all read it,
so they never disagree.

**Owner.** `tp add "Plug in the server" --owner human` (or `owner: human` in a bulk file, or
`tp edit ID --owner human`) marks a task only the owner can do. Such a task is never ready:
`tp next` never hands it out (it lists it in `details.human_owned` when nothing is ready), the Stop
hook does not count it as remaining work, and the session brief lists it under "Yours". It is still
a dependency like any other, and `tp check` warns `no-steps` when it has no `### Steps`. A
checkpoint is always the owner's, so `--owner` on one is `E_USAGE`. `tp list --owner human` lists
the owner's open tasks, checkpoints included (`--all` adds the closed ones). Storing it registers
the `owner` feature.

**`tp tree`** shows every milestone, focused ones first, with a health line —
`██░░░░░░ 2/8 · agent: 3 ready · 1 waiting · you: 2 · blocked: 1` — and, for a focused one, its
children and the checkpoints that gate it, one line each with its state and `you` for the owner's.
Other milestones fold to their heading and health line, and done tasks to one `✓ 4 done` line, so
the overview fits a terminal; `--all` expands every milestone, `--done` lists done tasks,
`--focus` shows only focused milestones, and `tp tree M-0002` shows one in full. `--lines` draws
the branches, `├─ M-0002` and `│  └─ ○ T-0014`, in the glyphs `--icons` picks: `╰─` for `nerd`,
`` |- `` and `` `- `` for `ascii`; `TP_TREE_LINES=1` draws them every time, and `--no-lines` leaves
them out for one run. `--json` gives the
same structure, with each task's `state`, `owner` and what it `waits_on`.

**`tp tree --all-projects`** is the level between the board and one project's tree: each registered
project's line, then one line per open milestone, with no task rows —
`M-0003  ███░░░░░ 3/8  Identity ★ · agent: 2 doing · blocked: 1`. The bars and fractions line up
from one project to the next. `--focus` keeps only focused milestones and names the projects with
nothing focused, `--done` brings back closed milestones, `--lines` hangs each project's milestones
off its line, and `--group`, `--sort` and `--desc`
work as on `tp status --all-projects`. In JSON each project row has `tree`: its `progress` and
its `milestones`, each `{id, title, status, focus, progress, health}`.

**Focus** is the owner's mark on the milestones being driven to completion: `tp focus M-0002`,
`tp unfocus M-0002`, `tp unfocus --all`. It is shown first in the tree and in the session brief,
with how much the milestone has grown since (`scope 8 at focus · +3 since 2026-11-30`, from the
event log). `tp next` offers a focused milestone's work before other work of the same priority;
priority still comes first, and focus never limits what can be started. Closing a milestone clears
it.

**Progress** answers where a project stands, in two figures. *Overall* is done out of all the work,
so a growing backlog shows as a figure that stalls or falls; *focus* is done out of the work under
focused milestones, the finish line the owner chose. Work is every task but milestones and cancelled
ones; the percent is rounded down, so nothing reads 100% until it is finished. Beside it, the
milestones done out of those not cancelled: a count, which only goes up as chunks finish.
`tp status` opens with `◔ 33% done · 1 of 3 · 2 left · focus ◑ 50% (1 of 2, M-0001)`, `tp tree`
with the project's bar, `estate  █░░░░░░░ ◔ 15% · 10 of 64 · 54 left`, and
`tp status --all-projects` gives every project's, with a total. Percents and bars are coloured
from red through amber to green, bold green at 100%, and the pie fills with the percent; set
`TP_ICONS=nerd` for a Nerd Font's icons, or `ascii` for none. In JSON each has `progress`:
`{done, total, left, percent, cancelled, milestones, focus}`, `milestones` being `{done, total}`,
`focus` `{milestones, done, total, left, percent}` or `null`, and `percent` `null` when there is no
work. [docs/spec-progress.md](../spec-progress.md) is the design.

**`tp mine`** is the owner's queue: everything waiting on them, what they can act on now
(`approve`, `answer`, `do`) first, then what comes up next with what it waits on. Each list is
ranked by how many open tasks the item frees, through dependencies and milestones. `--now` shows
only the first list; `--all-projects` gives one queue across the registry, ids qualified.

**Refusals name the frontier.** When `tp start`, `tp done` or `tp approve` refuses over unfinished
dependencies, the hint follows the chain to where work can happen now, and says who holds each
part: `T-0040 waits on C-0003, C-0004 (yours, ready now) and T-0038 (agent)`. The JSON has it in
`details.frontier`, bucketed `yours`, `agent`, `blocked`, `stuck` and `held`.
