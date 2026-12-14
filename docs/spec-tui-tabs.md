# The TUI as a cockpit: tabs, one tree, and runbooks you can work through — Design

Status: approved by the owner; built.

Built from the plan docs/superpowers/plans/2026-12-06-tui-tabs.md; where the build differs from this
text, §12 says how. This extends [spec-tui-drilldown.md](spec-tui-drilldown.md). Its screens
(Projects, Project, Mine, Unlock), its unlock walk and its `tp status --all-projects` split all
stay. What changes is how a person moves between those screens, how each one is laid out, and how
the owner's own tasks are read and done.

## 1. Why

The owner runs a dozen projects. Most of the work in them is done by agents. The slowest step is
the owner: an approval, an answer, a cable plugged in, a sign-in. While one of those waits, the
work behind it stops. `tp ui` exists to keep that flow moving. Its job is to answer, quickly:

- how is everything going, and what should I focus on;
- what is waiting on me, and which of it frees the most;
- what exactly do I do: a runbook to read, with commands to copy and tools to launch;
- and, when I want it, the whole plan of one project, or what stands between a goal and done.

Today, after the drill-down work, the owner finds it confusing:

- **19 keys in one footer.** Getting around and acting on a task are mixed together.
- **Screens stack.** Going back means retracing the stack, so it is easy to lose your place.
- **The Project screen shows two lists of the same tasks**, a queue over a tree, with nothing to
  say which is which.
- **Runbook text is plain.** A task's runbook is markdown, but the detail pane shows it as raw
  text.

The owner names the assignment screen of a finance TUI they use as the one that works best, because
of how it flows: few keys in view, a `?` help screen listing everything, two-key menus that show
their choices, and a key to jump to the next row still to do. Its Turbo Vision look is nostalgia;
its key model is what to copy.

### Goals

1. **Navigation and actions in separate places.** The footer only gets you around. The actions
   that apply to the selected item are listed beside it.
2. **Tabs.** There are four fixed views, always visible, and each keeps your place when you leave
   it.
3. **The owner's work flows.** Opening `tp ui` says what waits on the owner. The inbox orders it by
   what it frees, and after an action the cursor moves on to the next item by itself.
4. **Runbooks are readable and usable.** Markdown is rendered. Commands are numbered and copied
   with two keys. Links and terminals open with one key.
5. **One project is one tree.** Milestones hold their tasks. Who holds each task and its state are
   columns. A filter switches between what is left, everything, the owner's and the agents'.
6. **Projects can be sorted.**

### Non-goals

- A new look. `tp ui` keeps Textual's own themes; Ctrl+P switches them as today. No Turbo Vision.
- Editing a task's text in the TUI.
- A "last activity" sort. `tp status --all-projects` does not print activity, and the TUI shows
  nothing the CLI cannot (§2). It can come later, CLI first.
- A tab per project. There is one project tab, and it follows you.
- Mouse-first design. Clicks work where Textual gives them for free; every action has a key.

### Anti-goals (a failure even if every feature works)

- **The owner loses their place.** Leaving a tab and coming back must not move the cursor, change
  the filter or reset the sort.
- **An action is offered that would be refused.** The action row lists exactly the keys that would
  work on the selected item. A key that is not listed still answers, saying why it does nothing.
- **Something moves without the owner seeing why.** After an action, the auto-advance and the note
  say what happened. The cursor never jumps on a tab where the owner did not act.
- **The footer grows back.** It holds navigation only, at most ten entries, and the rest is under
  `?`.
- Everything the drill-down spec already rules out still holds:
  - an id is never cut short;
  - untracked is never shown as broken;
  - the TUI never shows or does what the CLI cannot;
  - an unresolved wait is never dropped.

## 2. Constraints

- **Textual, as today.** The rules of `CLAUDE.md` and `.claude/rules/cli-typer.md` apply:
  - logic lives in plain functions that Textual does not touch;
  - handlers only unpack an event and delegate;
  - nothing outside `tui/` imports textual.
- **CLI parity.**
  - Every action key maps to a `tp` command (`bindings.ACTION_KEYS`, `tests/test_parity.py`).
  - Every tab maps to the command that prints its data (`bindings.SCREEN_COMMANDS`).
  - What a copy key copies is text the CLI also prints.
- **Width and platforms.** The owner uses `tp ui` over ssh and tmux at 80 to 120 columns, on
  Windows Terminal and on Unix-alikes. Everything here must work at 80 columns.
- **Copy uses Textual's `copy_to_clipboard`, as `y` does today.** It works in terminals that
  allow OSC 52, Windows Terminal among them. Where it can't, the note still shows the text, so it
  can be selected by hand.

## 3. Approaches

- **A. Each tab is a Textual mode (chosen by the owner).**
  - A mode is a named stack of screens, and `switch_mode` moves between them at any time, even
    while a dialog is open in another mode.
  - Each mode's screen keeps its own cursor, filter and sort, and gets `ScreenResume` when it
    comes back to the front.
  - Today's four `ListScreen`s carry over. So do their re-read on resume, their refusals, the
    parity table and most tests.
- **B. One screen with `TabbedContent`.** It gives a clickable tab bar for free. But the four
  screens become widgets in one screen, so most of `screens.py` and its tests are rewritten, and
  an open dialog blocks every tab. Not chosen.
- **C. Keep today's stack and draw it to look like tabs.** Switching from Unlock to Projects would
  close Unlock. These are not tabs. Dropped.

My call: the project tree stays a `DataTable` with indented rows, and folding is our own. Textual's
`Tree` widget keeps no columns, so ID, Who and State could not line up.

## 4. Layout

Every tab has the same frame:

```text
 1 Projects  2 Mine (7)  3 auth  4 Unlock                          auth · 40% · focus M-0003
 ▶ Waiting on you: 7 across 3 projects · frees the most: auth:T-0024 → 5      (Projects only)
┌ list or tree ─────────────────────────────┐┌ detail ────────────────────────────────────┐
│ ...                                        ││ ID · Title                                 │
│                                            ││ fixed header fields                         │
│                                            ││ [action row: what applies, Space: all]      │
│                                            ││ rendered markdown, code blocks numbered     │
└────────────────────────────────────────────┘└─────────────────────────────────────────────┘
 1-4 tabs  ↑↓ jk move  Enter open  , sort  v show  / find  ? all keys  q quit
```

- **Tab bar.** One line. Each tab is numbered:
  - **Mine** shows the count of what waits on the owner.
  - **The project tab** shows the project's name, or `—` before one is opened.
  - **Unlock** shows its target's id once it has one.

  The right end of the bar is a short context line: the current project's percent and focus, or
  the order and filter in use.

- **List and detail** sit side by side. The list takes the larger share; the builder sets the
  proportions per tab. Below a width threshold, which the builder picks so that 80 columns is
  below it, the detail panel moves under the list instead.

- **Footer.** Navigation only, generated from the key table (§8). The entries shown change per tab
  (for example `Enter open` on Projects, `←→ fold` on a project tab), but there are never more than
  ten.

## 5. Tabs

There are four modes, always in this order:

| # | Tab | Holds | Same data as |
|---|---|---|---|
| 1 | Projects | every registered project, with its counts | `tp status --all-projects` |
| 2 | Mine | the owner's inbox, across projects | `tp mine --all-projects` |
| 3 | *project* | one project's tree | `tp --project NAME tree` (and `mine`) |
| 4 | Unlock | the chain under one target | `tp unlock ID` |

How you move between them:

- **Tab keys.** `1` to `4` switch tabs. `m` stays as a second key for Mine.
- **Enter on a project, from any tab,** puts that project in tab 3 and switches to it. The project
  tab then opens with the cursor on the item you came from, if it is in the tree. On Projects,
  "a project" means a project row. On Mine or Unlock, it means the selected row's project.
- **`U` on a task, from any tab,** puts its chain in tab 4 and switches to it. On a Projects row,
  it opens the project's focused milestone, as today. `U` on an Unlock row re-targets tab 4.
- **Escape goes back through everything you visited, like a browser (chosen by the owner).**
  - **The history.** Each move adds a step: switching tab, opening a project in tab 3, or opening
    a target in tab 4. A step records the tab and what it showed.
  - **Going back.** Escape returns to the previous step, and restores what that tab showed, with
    the cursor and folds remembered for it.
  - **Example.** Projects → auth → Unlock auth:M-0003 → Enter on a platform row leaves tab 3 on
    platform. Escape then gives Unlock auth:M-0003, then tab 3 on auth, then Projects.
  - **The ends.** With no step left, Escape does nothing, as Projects' Escape does today. The
    history lasts as long as `tp ui` runs.
  - **Number keys.** A `1` to `4` switch counts as a step too, so Escape after `2` goes back to
    where you were.
- **What a tab remembers.** *My call*, so that the owner never loses their place:
  - The project tab's **filter** belongs to the tab: open auth, choose "everything", then open
    platform, and platform shows everything too. It is a choice about how you like to look, not
    about one project.
  - **Folds and cursor** belong to each project, and are remembered for as long as `tp ui` runs.
    Come back to auth later and it is as you left it.
- **Opening on a hidden item.** When the item you came from is under a folded milestone, that
  milestone unfolds. When the filter hides the item, the filter is not changed. The cursor goes to
  the item's milestone instead, and a note says so, such as `T-0031 is hidden by "yours" · v a shows
  it`.
- **Tab 3 or tab 4 before anything opened it** shows a one-line hint, such as "Enter on a project
  opens it here", and its detail panel is empty.
- **`T`**, which today opens a row's project, does the same as Enter on a row in Mine and Unlock.
  It stays bound for anyone used to it.

## 6. Each tab

### 6.1 Projects

- **The waiting line.** It sits under the tab bar, on this tab only:
  `▶ Waiting on you: N across P projects · frees the most: PROJECT:ID Title → K`. When nothing
  waits, it says `Nothing waits on you`, dimmed. Enter with the cursor on the line, or pressing `w`
  from anywhere on this tab, goes to Mine with the cursor on that task. The line uses the same
  ranking as `tp mine --all-projects`.

- **Rows** keep today's columns: Project · Done · Miles · You · Agents · Blocked · Held · Focus.
  Untracked projects stay on one line under the table, and broken ones stay rows.

- **Sort**, under `,`:

  | Key | Order |
  |---|---|
  | `g` | by group (the default) |
  | `n` | by name |
  | `c` | by % complete, highest first |
  | `y` | by work waiting on the owner (the You count) |
  | `a` | by agent work ready |
  | `b` | by Blocked + Held |

  Pressing the same order again reverses it. Only the group order shows group headings; the other
  orders are flat. The right end of the tab bar says which order is in use.

- **Show**, under `v`:
  - `t`: tracked projects only (the default);
  - `o`: only those with something waiting on the owner;
  - `a`: everything, which puts untracked projects in as dimmed rows instead of the one line.

### 6.2 Mine: the inbox

- **Rows.** The same two sections as `tp mine --all-projects`, in its order (what it frees, then
  priority). The columns are Project · ID · Title · Do · Frees.
  - **"Yours now"** comes first. "Do" is the verb: do, approve, answer or decide.
  - **"Coming up"** follows under its own heading. These are the owner's items that still wait on
    something. "Do" reads `waits`. The detail panel's **waits** field gives the CLI's label, such
    as `C-0007 (yours) · T-0031 (agent)`.

  *My call:* keeping the section, rather than dropping it, keeps what Mine shows today and never
  hides a wait. The Mine tab's count, the Projects waiting line's N, `]`/`[` and auto-advance all
  use "Yours now" only.

- **Agents' work.** By default, a dim line follows: `agents can take: N (v a shows them)`. With
  `v a`, those rows follow under a heading.

- **Auto-advance.** After an action from this tab that takes the item out of the owner's list
  (approve, done, answer, unblock, fix), the cursor lands on the row that took its place. That is
  the next row down, or the last row if it was the last. Then a note says what happened. On other
  tabs, and after actions that leave the item in the list (note, priority, focus), the cursor
  stays on the item.

- **The note** after an action reads, for example,
  `✓ platform:T-0031 done · verify passed · freed T-0032 for an agent`. "Freed" lists the project's
  tasks that were not ready before the re-read and are ready after it, at most three by id, then
  `+N`. It is shown with `say`, as notes are today.

- **Next and previous.** `]` and `[` move to the next and previous owner's row, wrapping around.
  They are bound on every tab, where they move to the next row whose Who is "you".

### 6.3 The project tab: one tree

- **One table** replaces today's queue and tree. Its columns are ID · Title · Who · State.
  - Milestones are rows at the top level. A milestone's State is its percent, and a focused
    milestone has a `★` after its title.
  - A milestone's tasks are indented under it, and gates and checkpoints are in their place among
    them.
  - Tasks under no milestone come last, under a heading row `not under a milestone`.
  - **Who** is the task's owner as `tp tree` prints it (`transitions.effective_owner`), shown as
    `you` or `agent`, and `-` for a milestone. *My call:* this is what the CLI already shows, so
    `tp tree` needs no change. It is not the Projects counts' logic, which buckets by state.
  - **State** is the task's state word: ready, doing, blocked, needs decision, awaiting approval,
    waiting, done and so on. A held task reads `held: PROJECT:ID`. Blocked and held show here, not
    in Who.

- **Colour** marks Who and State: owner, agent, blocked, held and done each get their own. The
  builder picks the colours from the theme's variables. Colour is never the only signal, because
  the word is always in the cell.

- **Folding.** `←` folds the milestone under the cursor, and `→` unfolds it. Focused milestones
  and milestones with any of the owner's work start unfolded, and the others start folded. A
  folded milestone shows `(N)`, the number of rows hidden under it after the filter.

- **Show**, under `v`:

  | Key | Shows |
  |---|---|
  | `r` | what is left: open work and its milestones (the default) |
  | `a` | everything, done work too |
  | `y` | open tasks whose Who is you |
  | `g` | open tasks whose Who is agent |
  | `b` | open tasks that are blocked, stuck or held, whoever owns them |

  These filters may overlap: a blocked task of the owner's shows under both `y` and `b`.
  "Milestones with any of the owner's work", for folding, and `]`/`[` on this tab both mean open
  tasks whose Who is you.

  A milestone row shows when any task under it is shown. The tab's title line says which filter
  is on and how many rows it shows out of the total, such as `showing: remaining · 13 of 31`.

- A **heading row** is never selected, as today.

### 6.4 Unlock

- The chain under the target, as today: ID · Who · Title, with the summary line under the tab
  bar.
- The detail panel and action row work on its rows as on any other tab.

## 7. The detail panel

The same panel is used on every tab. From top to bottom it holds:

1. **The title line:** `PROJECT:ID · Title`, with the project in Mine and Unlock, where rows
   span projects.

2. **Header fields.** Labelled values, the same rows for every item of a kind, so the panel does not
   jump as the cursor moves:

   | Item | Fields |
   |---|---|
   | task or checkpoint | kind · who · state · frees · milestone · dependencies (each id with ✓ when done) · waits · verify command |
   | milestone | state (percent, focus) · children done of total · what it waits on · verify command |
   | project row (Projects tab) | group · root · percent and milestones · focus · the counts |

   A field the item lacks shows `-`. A long value is cut with `…`, and its full text is in
   `tp show`.

3. **The action row.** It lists exactly the keys that would work on this item now. It is computed
   by the same function that decides refusals (§8), so the two never disagree. It ends with
   `Space: all`.

   "Would work" means every check the CLI makes before it runs. *My call:* this covers:
   - the task's state;
   - open dependencies (`E_DEPS_NOT_DONE`, using `refusal.deps_refusal`'s logic);
   - waits that are not met;
   - the checks `tp approve` makes.

   Today's TUI checks in `tui/selection.py` are shallower than the CLI's. So the first step of
   this work is a shared precondition function outside `tui/`, which the CLI's refusals and the
   TUI's action row both call, with its own tests. A failing verify cannot be known in advance.
   It is the one accepted surprise: `d` is offered, and its failure is reported as today.

4. **The description**, rendered as markdown with Textual's `Markdown` widget, in a scrolling
   area.
   - Each fenced or indented code block gets a number, `[1]`, `[2]` and so on, in reading order,
     shown before the block.
   - The panel scrolls with `Shift+↑` and `Shift+↓`, or `Ctrl+↑` and `Ctrl+↓`; the builder picks one
     pair that Windows Terminal passes through.

5. **On a project row,** the panel shows the project's summary instead, as today, with the
   `tp --project NAME status` line.

**Copy menu, `y`:**

| Key | Copies |
|---|---|
| `1`–`9` | that code block's text, exactly as written |
| `y` | the item's qualified id |
| `c` | the `tp` command the action row's first key would run |

The menu lists the start of each block's text beside its number. `Y` keeps copying the command in
one key, as today. After a copy, a note says what was copied, cut to one line.

**Links, `o`:** as today. One link opens; several open a picker. The action row shows `o links (N)`
when there are any.

## 8. Keys

All keys are declared once, as a table of entries, each with its key, action, group, a help line,
and a short footer name only if it is shown in the footer. That table builds:

- the Textual bindings;
- the footer;
- the `?` help screen;
- the action row's candidates;
- the parity test's list.

This is that TUI's keymap pattern, re-written for this codebase. A two-key command opens a small
menu listing its second keys, which any other key cancels.

| Group | Keys |
|---|---|
| Tabs | `1` `2` `3` `4`, `m` (Mine), `Esc` (back to the tab you came from) |
| Move | `↑` `↓` `j` `k`, `PgUp` `PgDn` `Ctrl+U` `Ctrl+D`, `Home` `g g`, `End` `G`, `]` `[` (next or previous of yours), `←` `→` (fold, project tab) |
| Find | `/` opens a find bar that narrows the rows as you type; `Esc` clears it |
| View | `,` sort (Projects), `v` show, `Enter` open project, `U` unlock, `T` open project |
| Act | `a` approve, `d` done, `n` answer, `N` note, `u` unblock, `f` focus, `p` priority, `x` fix dependency, `t` terminal, `o` links, `A` agent… (`A c` Claude), `y` copy…, `Y` copy command, `Space` all actions |
| App | `r` reload, `?` / `F1` help, `q` quit, `Ctrl+P` command palette |

- **Kept:** every action key keeps its meaning from `docs/spec-tui.md` §5. `n` stays Answer and `N`
  stays Note, which is why next and previous of yours are `]` and `[`, not that TUI's `n` and `N`.
- **Changed:** `y` now opens the copy menu, and `y y` copies the id as `y` did before.
- **The `Space` menu** lists every action, those that would be refused included, each with its
  reason, so it doubles as "why can't I approve this?".
- **The footer** shows navigation entries only. Actions show in the action row, and every key shows
  in `?`.

## 9. Modules

The builder settles this split. The intent:

| Module | Role |
|---|---|
| `tui/keymap.py` | the key table, chord menus, the help screen, and building bindings and the footer from them |
| `tui/tabs.py` | the tab bar widget and the mode wiring: which tab came before, what tab 3 and tab 4 hold |
| `tui/screens.py` | the four screens, now one per mode, each laid out as list plus detail |
| `tui/project_rows.py` | plain functions: the one tree's rows with folding and filters |
| `tui/detail_view.py` | plain functions: the header fields, the action row and the numbered code blocks |
| `tui/sorting.py` | plain functions: the Projects orders |
| `tui/advance.py` | plain functions: where the cursor goes after an action, and what was freed |

`tui/widgets.py`, `detail.py`, `overview.py`, `unlock_rows.py` and the rest change as needed. The
module docstrings describe the flow, as `CLAUDE.md` asks.

## 10. Testing

- **Plain functions without Textual:** the tree with each filter and fold state, the sort orders,
  the action row for each item state against the refusal function, the numbered code blocks,
  auto-advance positions (middle, last, only row) and the freed list.
- **Pilot:**
  - `1` to `4` switch tabs, and each keeps its cursor and filter across switches.
  - Enter from Projects, Mine and Unlock fills tab 3, and Escape returns.
  - `U` fills tab 4.
  - Auto-advance happens after `d` on Mine and not on the project tab.
  - The copy menu copies block 2. Patch the app's clipboard, or read what it was given.
  - `?` lists every key.
  - At 80 columns, the detail panel sits under the list, and no id or count is cut.
- **Parity:** every entry in the key table with an action is in `ACTION_KEYS`, or is navigation.
  Every mode is in `SCREEN_COMMANDS`, and each argv parses.
- **Existing tests** keep passing, or are rewritten to the new layout, never deleted without a
  replacement covering the same behaviour.

## 11. Left to the builder

- Colours, glyphs, panel proportions and the width threshold for stacking.
- How many lines the header takes per kind.
- Whether the tab bar is Textual's `Tabs` or a `Static`.
- The scroll keys for the description (§7).
- The exact wording of hints and notes, within the rules above.
- Whether the Projects tab's show and sort are remembered after `tp ui` exits. The default: not
  remembered; each start is fresh.

## 12. Built differently

Where the build reads otherwise than the text above. `?` in `tp ui`, and the README's key table,
list the keys as built.

- **Mine has a third section** (§6.2): "Can't read", after "Coming up", holds each project whose
  store fails to load.
- **"decide" never shows in Do** (§6.2): Do is the queue's own verb, which is do, approve or answer.
- **`v o` on Projects keeps broken projects as rows** (§6.1), since one may hide the owner's work.
- **The command `Y` and `y c` copy** (§7) is that of the first offered key of `a`, `d`, `n`, `u` and
  `x`; a note or a launch is never the item's work. With none offered, there is no command, and
  the action row leaves `Y` out: it would refuse.
- **Escape on a narrowed tab** (§5, §8) clears the find first; the next Escape goes back a step.
- **Finding on the project tab** (§6.3) looks under folded milestones too: while the find bar holds
  text the tree is laid out unfolded, `←` and `→` change nothing, and the folds come back when it
  is cleared. A row is found by its qualified id, `api:T-0001`, as well as by its cells.
- **Auto-advance on a narrowed Mine** (§6.2) moves over the rows shown: the next one shown, else
  the first row shown.
