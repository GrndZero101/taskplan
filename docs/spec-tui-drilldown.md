# The TUI, by project: overview, drill-down and unlock — Design

Dec 5, 2026 · @owner · follows `docs/spec-tui.md` (the TUI as first built)

Keys today: [The TUI reference](reference/tui.md#the-tui-tp-ui) · what changed:
[tabs spec](spec-tui-tabs.md) §12.

## 1. Why

`tp ui` opens on one queue that merges every registered project, ranked by what each item frees.
With twenty projects registered, the rows interleave (billing, then auth three times, then
platform, then webapp, then billing again), the `project:ID` cell is truncated to
`billing:C-0…`, and the ten projects that simply have no plan yet are listed as ten
"error" rows. A person running ops, engineering or AI work across these projects cannot see at a
glance how each project is doing, nor what stands between them and a goal that spans projects.

The owner wants three things, in this order of use:

1. **How is each project going?** One screen, one row per project.
2. **What does this project need?** Drill into one project and see only its work.
3. **What unlocks this goal?** Pick a milestone, such as webapp's "Stage 4b: Build", and see the
   chain beneath it, across projects: what must happen, in which project, and which steps are the
   owner's. webapp is the motivating case: it needs platform vending certificates, the file server's
   hosting stack available, and the auth service working at a basic level, before it can be built.

### Goals

1. A **Projects** screen as the home screen: one row per tracked project with its progress,
   milestones, focus, and counts of work by who holds it.
2. A **Project** screen for one project: its queue and its tree, ids in their own column.
3. An **Unlock** screen for one milestone or task: the chain of open work beneath it, followed
   across projects through `waits_on`, every leaf labelled with who can act on it.
4. The cross-project queue of today's home screen kept as the **Mine** screen, with **Project** and
   **ID** as separate columns.
5. `tp unlock ID`: the CLI command for the Unlock screen, so the TUI still does nothing the CLI
   cannot (the owner's rule from `docs/spec-tui.md`).

### Non-goals

- Recording the cross-project links. Cutting an "MVP" milestone in auth, planning
  hosting's milestones, and adding webapp's `--wait`s on them is planning work in those
  projects' own sessions, done after this ships.
- Editing waits or dependencies from the TUI.
- A drawn graph (boxes and arrows). The chain is an indented tree, which a terminal over ssh shows
  well.
- Live refresh (still `docs/spec-tui.md` section 9).
- New actions. Every action key keeps its meaning and its CLI command.

### Anti-goals (a failure even if every feature works)

- **The Unlock screen looks clear when it is not.** A wait whose project cannot be read, or whose
  target no longer exists, must show as such, never be dropped. An unknown is not a green light.
- **An id is cut short.** The ID and Project columns never truncate; the title gives way first.
- **A project with no plan reads as broken.** Untracked projects are one quiet line, as
  `tp status --all-projects` already treats them; only a project whose store fails to load is an
  error.
- **The TUI can do something the CLI cannot**, now including showing something: each screen
  names the CLI command that prints the same data.

## 2. Constraints

Everything in `docs/spec-tui.md` section 2 still holds: the `tui` extra, Windows and POSIX, no
logging to the screen, one responsibility per module, handlers that unpack and delegate to plain
functions, Pilot tests, the sanctioned `run_screen` patch. Usable at 80 columns over ssh and tmux,
with no mouse.

## 3. Approaches

1. **Drill-down screens — chosen** (the owner, 2026-12-05). Projects → Enter → Project → `U` →
   Unlock, Escape back; Mine one key away. Each screen gets the full width, which the overview's
   figures need at 80–120 columns, and it extends the screen stack the tree screen already uses.
2. **Two panes, mail-client style.** A project list on the left (with "All" at the top) and the
   selected project's queue on the right. Rejected: with the detail pane it is three columns,
   cramped below ~140 columns, and the health figures do not fit a narrow list.
3. **One queue, grouped under project headings.** Rejected: it fixes the interleaving but gives no
   per-project health, which is the first thing the owner asked for.

## 4. Screens

Every screen keeps the detail pane on the right (or below, at narrow widths, as today) and the
footer of keys. Escape goes back one screen; `q` quits from anywhere.

### 4.1 Projects (home)

The data of `tp status --all-projects` (`board.status_rows`), with the counts section 4.6 adds to
it.

```text
Projects                           done  miles  focus                 you  agents  blocked  held
infra
  platform                        ◔ 21%   0/10  -                       2       3        0     0
  hosting                         ○  0%   0/0   -                       0       1        0     0
trust
  auth                            ◔ 30%   2/3   M-0003 Stage 3: build   3       2        0     0
  api                             ◑ 45%   3/7   -                       0       2        0     0
work
▸ webapp                          ◑ 66%   5/7   M-0007 Stage 4b       1       0        0     0
  billing                         ◑ 52%   …
10 untracked: dotfiles, notes, scratch, …
```

- Rows are grouped under their registry group, groups and projects in name order. A heading row
  is not selectable.
- **you**: tasks in the owner's queue now (`Queue.now` for that project). **agents**: ready plus
  doing, not the owner's. **blocked**: blocked plus stuck, whoever owns them (a task blocked on the
  owner's *decision* is counted under **you**, never here). **held**: waiting on another project.
  Each open task falls in at most one count, by its one `taskstate.State`; a task merely waiting
  on work in its own project is in none.
- These counts are what `tp status --all-projects` prints after section 4.6; the screen and the
  command read them from the same function, so they cannot drift.
- A project whose store fails to load keeps its row, marked broken, its reason in the detail pane.
- Untracked projects (registered, no `.plan/`) are one line at the bottom, never rows.
- Enter opens the Project screen; `U` opens Unlock on the project's focused milestone (or says
  there is none); `m` opens Mine; `r` reloads.
- The detail pane shows the selected project's root, group, focus, and its CLI equivalents:
  `tp --project NAME status`, `tp --project NAME tree`.

### 4.2 Project

One project, two tables stacked: its **queue** (the owner's items now, then coming up) and its
**tree** (every row of today's tree screen, `tui.rows.tree_rows`: each milestone, then its gates and
children, then the tasks in no milestone). Tab moves between them. No Project column: the screen's
title names the project. The tree keeps every row, not only milestones, because agent-owned tasks
that are blocked or stuck never reach the owner's queue; today's tree screen is the only place
their unblock and fix-dependency keys are reachable, and this screen replaces it. *(Builder check;
our call.)*

```text
webapp  ◑ 66% · 5 of 7 milestones · focus M-0007 Stage 4b: Build
Yours now
  C-0003   Checkpoint 3: Owner reviews UI       approve   frees 2
Tree
  M-0006   Stage 4a: Foundations, attended      todo      0/0
  M-0007   Stage 4b: Build                      focus     0/0
  C-0003   Checkpoint 3: Owner reviews UI       human
```

All action keys work on a selected row exactly as on today's home and tree screens. `U` opens
Unlock on the selected row (a milestone or a task). This screen replaces today's separate tree
screen; `T` from Mine opens it for the selected item's project.

### 4.3 Unlock

The chain of open work beneath one target, as an indented tree, with a summary line.

```text
Unlock webapp:M-0007 Stage 4b: Build     left: 3 yours · 6 agent · 1 can't read · across 3 projects
M-0007 Stage 4b: Build
└ M-0006 Stage 4a: Foundations, attended
  ├ C-0003 Owner reviews UI                              you
  ├ platform:M-0003 Phase 4: Vending                     met
  ├ auth:M-0004 MVP: logins work
  │ ├ T-0031 Deploy the auth service                     agent
  │ └ C-0006 H4 Owner: first login                       you
  └ secrets:M-0002 Keys custody                          can't read: holds no .plan/
```

What the walk follows, from the target down (section 5): a milestone's open children, every open
`depends_on`, and every `waits_on` into the other project. The rows are tasks, with qualified ids,
so every action key works on them as elsewhere; this is where the owner works the chain from the
bottom up. The detail pane shows `tp unlock QUALIFIED-ID`.

### 4.4 Mine

Today's home screen, unchanged in data (`tp mine --all-projects`), with columns
`Section · Project · ID · Title · Action · Frees · Milestone`. The Unreadable section lists only
projects whose store fails to load, not untracked ones. Enter on a row opens its Project screen.

### 4.5 Keys

Unchanged: every action key in `docs/spec-tui.md` section 5. New or changed:

| Key | Where | Does |
| --- | --- | --- |
| Enter | Projects, Mine | open the Project screen |
| `U` | Projects, Project, Mine | open Unlock on the focused milestone (Projects) or the selected row |
| `m` | anywhere | open Mine |
| Tab | Project | move between the queue and the tree |
| Escape | any but Projects | back one screen |
| `T` | Mine | open the selected item's Project screen (was: the tree screen) |

`u` stays unblock everywhere, including on Unlock rows, where blocked leaves are worked; Unlock
takes `U`, as `T` and `Y` already pair with lower-case keys. *(Builder check; our call.)*

### 4.6 `tp status --all-projects` gains the split

The owner's decision (2026-12-05): the CLI gains the Projects screen's counts, rather than the
screen showing only what the CLI prints today. Someone watching agents needs "is this waiting on
me or on them?" in the terminal too.

- **JSON**: each open project's `status` object gains `yours`, `agents`, `blocked_or_stuck` and
  `held`, as section 4.1 defines them. Every existing key keeps its name and meaning, so a script
  reading `ready`, `doing`, `blocked` or `waiting` today is unaffected. *(Our call: additive only.)*
- **Table**: the columns become
  `Project · Group · Done · Left · Milestones · Focus · You · Agents · Blocked · Held`: the last
  four replace `Ready · Doing · Blocked · Waiting`, Blocked and Held carrying the new meanings.
  Ready and Doing leave the table (they remain in the JSON and in single-project `tp status`); the
  table must still fit 80 columns. *(Our call.)*
- One function computes the counts from a project's tasks, queue and waits; `board.status_row`
  and the Projects screen both call it.
- README's command reference and its "Projects on this host" section say what changed in the
  table, and that the JSON change is additive.

## 5. The unlock walk

A plain function, no Textual: `unlock.build_unlock(target, snapshot, reader) -> UnlockTree`.

- **Start**: the target, a qualified id. Its node lists what it waits on.
- **A milestone's** open children are its prerequisites, as `tp done M-ID` requires them closed.
  Checkpoints shown as a milestone's gates in the tree depend on the milestone, so they come
  after it and are not walked.
- **`depends_on`**: each open dependency, in the same project, is walked.
- **`waits_on`**: each entry is resolved with the same `WaitReader` that `tp start` uses, so "met"
  means exactly what it means there: done on that project's `main_ref`.
  - **met**: a leaf, marked met.
  - **open**: walked into, using that project's tasks from the snapshot (its working store), so its
    sub-chain shows current progress. When the working store already has it done but `main_ref`
    does not, the node says "done, not on main yet" and is not walked further.
  - **not on main yet**: `WaitReader` reports it missing, but the other project's working store
    has it. This is the usual state while a planning branch in that project is unmerged, such as
    auth's new MVP milestone. It is walked from the working store like an open entry, and its node
    says "not on main yet", so a planned link reads as planned, not broken. *(Builder check; our
    call.)*
  - **missing** (in neither the committed nor the working store) and **unavailable** (the project
    cannot be read): a leaf, saying so. These are the anti-goal of section 1 and are counted in the
    summary under their own labels, "missing" and "can't read".
- **A leaf** is an open task with nothing open beneath it. It is labelled by who can act, with the
  buckets of `taskstate.Frontier`: you, agent, blocked, stuck.
- **Closed** work (done, cancelled) is not shown.
- **Repeats and cycles**: the walk keeps a seen set of qualified ids. A node reached a second time
  is shown once more as a one-line reference ("see above"), never expanded again, so a cycle or a
  shared dependency cannot loop or blow up the tree.
- **Summary**: the count of leaves per label, and the number of distinct projects in the tree.

`tp unlock ID [--json]` prints the same tree (rich tree; with `--json`, the nested structure with
each node's qualified id, title, label and children). It takes a qualified or bare id like every
other command.

## 6. Modules

- `unlock.py` — the walk and its dataclasses (section 5).
- The per-project counts of section 4.6, beside `board.status_row` (a module of their own if
  `board.py` would grow past the rules); `render/board.py` prints the new table columns.
- `render/unlock.py` — the rich tree for the CLI; `commands/unlock.py` — `tp unlock`.
- `tui/` — the Projects, Project, Unlock and Mine screens, and the rows each shows, kept as plain
  functions in the style of `tui/rows.py` (split by screen if a module grows past the rules).
  `tui/data.py` gains what the Projects screen counts per project; it already loads every
  project's tasks and queue.
- The parity test of `docs/spec-tui.md` section 4 gains a second table: each screen and the CLI
  command whose data it shows.

## 7. Testing

- `unlock`: against temp stores in a temp registry: a milestone's children; a `depends_on` chain;
  a `waits_on` into another project, met, open, not on main yet, missing and unavailable; "done,
  not on main yet";
  a cycle across two projects; a shared dependency reached twice.
- `tp unlock`: end to end through `main`, plain and `--json`.
- The counts of section 4.6: one project holding each kind (yours, an agent's ready and doing, an
  agent's blocked and stuck, a needs-decision task counted as yours, a held task); `tp status
  --all-projects` prints them in the table and `--json`, and the existing JSON keys are unchanged.
- TUI, Pilot, headless: Projects renders grouped rows and the one untracked line; Enter, `U`, `m`,
  Tab, Escape navigate as section 4.5 says; an action key on an Unlock row builds the right
  request; `u` on an Unlock row still unblocks; ID and Project cells are never truncated at 80
  columns.

## 8. Left to the builder

Colours, glyphs and column widths (the ID and Project columns excepted); whether group headings
are rows or a Group column at narrow widths; the order of children within a node; how the Unlock
tree scrolls; the module split within `tui/`; test layout, following the existing suites.
