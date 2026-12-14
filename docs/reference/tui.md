# The TUI: `tp ui`

A full-screen view of every project, what waits on you, and what unlocks a milestone.

## The TUI: `tp ui`

`tp ui` opens every registered project as a full-screen app, with `--group G` to narrow it. It
needs the optional extra: `uv tool install 'taskplan[tui]'` (or `pip install 'taskplan[tui]'`). It
reads every store when it opens, re-reads a project after acting on it, and `r` re-reads them all.

Run inside a registered project, or any folder below its root, it opens on that project in tab 3,
with Projects one Escape away; anywhere else it opens on Projects. When the folder's plan is not
registered, or `--group` leaves its project out, it opens on Projects with a note saying so, and for
an unregistered plan the `tp projects add` command that registers it. `tp ui --project NAME` opens
on NAME from anywhere, and `--start here|projects|mine` picks the tab for one run. To always open on
one tab, set it in the project registry by hand (`tp projects` keeps the table when it rewrites the
file):

```toml
[ui]
start = "projects"   # "here" (the default), "projects" or "mine"
```

It has five tabs, always in this order, each a list beside a detail pane and each showing the data
of one `tp` command (a test parses each one with the real CLI). Below 100 columns the detail pane
moves under the list.

| # | Tab | Shows | The CLI command |
| --- | --- | --- | --- |
| 1 | Projects | every project's progress, focus and counts, grouped; under it, untracked ones on one line; broken ones stay rows | `tp status --all-projects` |
| 2 | Mine (N) | what waits on you across every project: "Yours now", "Coming up", projects that "Can't read", then a line counting the work agents can take | `tp mine --all-projects` |
| 3 | *project* | one project as one tree: ID · Title · Who · State, milestones holding their tasks, a `★` after a focused milestone's title | `tp --project NAME tree` |
| 4 | Unlock | the chain of open work beneath one task or milestone, across projects, with its summary | `tp unlock ID` |
| 5 | Decisions (N) | every decision waiting on you across every project, blocking first, then by what each frees; the detail pane opens with its card | `tp decisions --all-projects` |

- **Moving between tabs.** `1` to `5`, or a click on a tab's pill in the bar along the top, switch
  tabs (with a [Nerd Font](https://www.nerdfonts.com/), `TP_NERD_FONT=1` rounds the pills' ends),
  and each keeps its cursor, sort and filter. Enter on a row of Projects, Mine, Unlock or Decisions
  puts its project in tab 3, the cursor on that row; `T` does the same. `U` puts the selected task's
  chain in tab 4, or, on Projects, the project's focused milestone. Escape goes back through every
  tab and subject you visited, like a browser.
- **Projects.** The line above the table says what waits on you and which task frees the most;
  Enter on it, or `w`, goes to Mine on that task. `,` sorts and `v` chooses which projects show;
  the tab bar names both. Sorted by group, each group's heading (`▾ trust · 3 projects`) sums its
  projects' Done, Miles and You, with the projects indented beneath it; `←` folds the group the
  cursor is on or under, to its heading alone (`▸`), and `→` unfolds it. Folds last until you quit,
  and a find that lands in a folded group unfolds it.
  Each project's name is marked with where it stands, coloured from the theme and also with a glyph,
  so it reads without colour: `◆` waits on you (yellow), else `●` agents at work (green), else `✖`
  stuck (red): work is left but nothing can move, all of it blocked, stuck, held or waiting on
  those; else `✓` nothing open (dim). Blocked work alone does not make a project red while you or an
  agent can still move some of it; the Blocked and Held columns count it either way. Its Done cell
  takes the same colour, and a group's heading takes its worst project's. `?` shows the legend.
- **Mine.** Rows are ordered by what each frees, then priority. After you approve, finish, answer,
  unblock or fix a row here, the cursor moves on to the row that took its place, and a note says
  what happened, such as `✓ platform:T-0031 done · verify passed · freed T-0032 for an agent`.
- **The project tab.** `←` folds the milestone under the cursor and `→` unfolds it; `v` filters
  the tree to what is left, everything, yours, the agents' or the blocked.
- **Find.** `/` opens a find bar under the list, on every tab. As you type, the rows narrow to those
  with a cell holding the text, whatever its case, each with its heading or milestone, or on Unlock
  the chain above it. On the project tab a task's qualified id, `api:T-0001`, finds it too. Enter
  goes back to the list, still narrowed; Escape clears the find and shows every row again. While it
  narrows the project tab, the tree shows unfolded and `←` and `→` do nothing.
- **The detail pane** shows the selected item: its title, the same header fields for every item of a
  kind, an action row listing exactly the keys that would work on it now (click one to run it), then
  its runbook as rendered markdown. Each code block sits under a bar with its number and language
  and a clickable `⧉ copy` that copies the whole block (and, inside tmux, `▶ send`, which pastes it
  into the shell pane); the current block's bar is highlighted. A key that is not listed still
  answers, saying why it does nothing. `Space` lists every action, those that would be refused with
  their reason. `c` (or `y`) opens the copy menu: `c j` copies the next code block and `c k` the
  previous one, `c c` the current one again, `c h` the whole block under the mouse (or holding your
  mouse selection), `c 1`-`c 9` a block by its number, `c i` the id and `c m` the command. The
  current block is the one last copied or sent; on another task it starts again before block 1, so
  `c j` copies a runbook's blocks in order, the pane scrolling to show each one (or its top, when it
  is taller than the pane). `Y` copies the command at once, which is that of the first offered of
  `a`, `d`, `n`, `u` and `x`. With none of those offered there is no command, and the action row
  leaves `Y` out. Every two-key menu (`c`, `s`, `v`, `g`, `A`, `,`) lists its second keys: press
  one, or move to a line with the arrows and press Enter, or click it. Escape cancels.

`--group` narrows the Projects and Mine rows only: Unlock still follows a wait into a project
outside the groups, as `tp unlock` does. `Ctrl+P` opens a palette of every action: type a few
letters of one, such as `done`, and press Enter. The footer shows only the keys that get you around;
`?` lists every key. A key used on a tab it does not work on, such as `,` off Projects or Enter on
the project tab, does nothing and says which tabs it works on:

| Group | Key | Does |
| --- | --- | --- |
| Tabs | `1` | Projects tab |
| Tabs | `2` | Mine tab |
| Tabs | `3` | Project tab |
| Tabs | `4` | Unlock tab |
| Tabs | `5` | Decisions tab |
| Tabs | `m` | Mine |
| Tabs | `Esc` | Back to the last tab; on a narrowed tab, clear the find first |
| Move | `↑, k` | Up |
| Move | `↓, j` | Down |
| Move | `PgUp` | Page up |
| Move | `PgDn` | Page down |
| Move | `Ctrl+U` | Half a page up |
| Move | `Ctrl+D` | Half a page down |
| Move | `Home` | Top |
| Move | `g` | Go to… |
| Move | `End, G` | Bottom |
| Move | `Shift+↑` | Scroll the detail up |
| Move | `Shift+↓` | Scroll the detail down (Windows Terminal passes both through) |
| Move | `]` | Next of yours |
| Move | `[` | Previous of yours |
| Move | `←` | Fold the group (Projects) or the milestone (project tab) |
| Move | `→` | Unfold the group (Projects) or the milestone (project tab) |
| Move | `g g` | Go to: Top |
| Find | `/, Ctrl+F` | Find: narrow the rows as you type; Esc clears it |
| View | `,` | Sort |
| View | `v` | Show |
| View | `Enter` | Open project |
| View | `w` | Go to the task that frees the most |
| View | `i` | Insights: progress, bottlenecks, what to do first |
| View | `>` | Widen the detail pane |
| View | `<` | Narrow the detail pane |
| View | `z` | Detail pane full width, or back |
| View | `U` | Unlock |
| View | `T` | Open project |
| View | `, g` | Sort projects: By group |
| View | `, n` | Sort projects: By name |
| View | `, c` | Sort projects: By % complete |
| View | `, y` | Sort projects: By work waiting on you |
| View | `, a` | Sort projects: By agent work ready |
| View | `, b` | Sort projects: By blocked and held |
| View | `v t` | Show projects: Tracked projects |
| View | `v o` | Show projects: Only those waiting on you |
| View | `v a` | Show projects: Everything, untracked too |
| View | `v a` | Show mine: The agents' work: list it, or count it |
| View | `v r` | Show the project's tasks: What is left |
| View | `v a` | Show the project's tasks: Everything, done too |
| View | `v y` | Show the project's tasks: Open tasks that are yours |
| View | `v g` | Show the project's tasks: Open tasks that are the agent's |
| View | `v b` | Show the project's tasks: Blocked, stuck or held |
| Act | `a` | Approve |
| Act | `d` | Done |
| Act | `n` | Answer, or settle a decision |
| Act | `N` | Note |
| Act | `u` | Unblock |
| Act | `f` | Focus the milestone |
| Act | `p` | Priority |
| Act | `x` | Fix a dependency |
| Act | `t` | Terminal |
| Act | `o` | Links |
| Act | `A` | Agent… |
| Act | `c, y` | Copy… |
| Act | `s` | Send a block to the shell pane… |
| Act | `Y` | Copy command |
| Act | `Space` | Every action, and why one would be refused |
| Act | `c j` | Copy: Next code block |
| Act | `c k` | Copy: Previous code block |
| Act | `c c` | Copy: Current code block again |
| Act | `c h` | Copy: Block under the mouse, whole |
| Act | `c 1` | Copy: Code block 1, and 2-9 likewise |
| Act | `c i` | Copy: Task id |
| Act | `c m` | Copy: Command |
| Act | `s j` | Send to the shell pane: Next code block |
| Act | `s k` | Send to the shell pane: Previous code block |
| Act | `s c` | Send to the shell pane: Current code block again |
| Act | `s h` | Send to the shell pane: Block under the mouse, whole |
| Act | `s 1` | Send to the shell pane: Code block 1, and 2-9 likewise |
| Act | `A c` | Agent: Claude |
| App | `r, F5` | Reload |
| App | `S` | Sync: git fetch every project; mark ahead, behind, dirty |
| App | `?, F1` | All keys |
| App | `q` | Quit |
| App | `Ctrl+P` | Command palette |

On Projects, `S` (or the `S sync` chip in the detail pane, or "Sync" in the Ctrl+P palette) runs
`tp projects sync` without `--pull` or `--push` on the projects the tab lists: a `git fetch` in
each, off the screen, which stays usable while it runs. When it finishes, each project's Sync cell
shows chips for where it stands against its upstream: `↑N` ahead, `↓N` behind, `dirty`, `in step`,
or `no upstream`, `fetch failed` or `skipped`. The detail pane says the branch, its upstream and
why a fetch failed. Nothing is merged or pushed; the markers stay until the next `S`.

`tp ui` stays current without `r`. Every two seconds it checks each project's `.plan/events.jsonl`
and `tasks.jsonl` and reads again only the projects that changed, so work done by an agent in
another window shows up on its own. It also reads every project again when a terminal or `claude`
run in its own window returns. A reload keeps the tab, the selected task, the scroll position and
the find bar.

`>` and `<` widen and narrow the detail pane in steps of a tenth, or drag the line between the list
and the pane with the mouse; `z` shows the pane across the whole width, for working through a long
runbook; the split holds on every tab until `tp ui` quits. Below 100 columns, where the pane sits
under the list, they change its height instead. Code blocks in the pane wrap rather than run off its
edge; `c` and a block's number still copy the block as written.

Inside tmux, `t` opens the shell as a pane beside `tp ui` rather than in a new window, so the
runbook stays in view while you work through it; `tp open --terminal` does the same. `s` and a
block's number then paste that block into the pane, as a bracketed paste: nothing runs until you
press Enter there; `s j`, `s k`, `s c` and `s h` work as the copy menu's do, on the same current
block. Outside tmux, `t` opens a window as before and `s` says to copy with `c`.
When the task's runbook names absolute paths to folders that exist on this machine, `t` asks which
to open the shell in, the project root first; `tp open --terminal --dir PATH` does the same from
the command line. A path is only ever the shell's working directory; nothing in it is run.

The action keys, and the CLI command each runs:

| Key | Does | The CLI command |
| --- | --- | --- |
| `a` | approve a checkpoint, after asking; its verify output is shown if it fails | `tp approve ID` |
| `d` | finish one of your own (`owner: human`) tasks, after asking | `tp done ID [--force-start]` |
| `n` | answer an open question; on a decision, pick an option, the recommendation or the agent | `tp answer ID N TEXT`, `tp decide ID N KEY` |
| `N` | add a note | `tp note ID TEXT` |
| `u` | unblock, after asking | `tp unblock ID` |
| `f` | focus the task's milestone, or clear its focus | `tp focus ID` / `tp unfocus ID` |
| `p` | set the priority, 0 to 3 | `tp edit ID --priority N` |
| `x` | fix a dependency on a cancelled task: swap in its replacement, or drop it | `tp edit ID --rm-dep X [--add-dep Y]` |
| `t` / `o` / `A c` | a terminal at the project, a link from the task, or `claude` on the task | `tp open ID --terminal\|--browser\|--claude` |

Every action key runs exactly what its CLI command runs (a test parses each one with the real CLI),
so the TUI never does what the CLI cannot. Agent-side actions — start, block, cancel, and done on
an agent's task — stay in the CLI.

**`tp open ID --terminal | --browser | --claude [--link N] [--print]`** launches at the project's
root. A terminal or claude opens, in order: in this host's launcher, if the registry sets one; in a
new tmux window when run inside tmux; else in the foreground, the TUI suspended until it exits.
claude starts with only the task's id in its prompt; nothing from a task's text is ever run, and a
link is opened only if it is http(s). Without a display and without a browser launcher — over ssh,
say — `--browser` prints the link, and the TUI shows and copies it. `--print` shows what would run.
Set the launchers in the registry by hand; `tp projects` keeps the table when it rewrites the file:

```toml
[launch]
terminal = ["wezterm", "start", "--cwd", "{cwd}", "--"]   # {cwd}, as a whole element, is the root
browser = ["firefox", "--new-tab"]
```

The TUI copies (`c`, `Y`, a link, or text you drag over with the mouse and copy with `ctrl+c`)
with OSC 52, which reaches your local clipboard over ssh, and through tmux when tmux has
`set -g set-clipboard on`. On a local desktop it also hands the text to the system's clipboard
command, so a copy lands even where OSC 52 is dropped: `wl-copy` under Wayland, else `xclip` or
`xsel` under X, and `pbcopy` on macOS, whichever is installed. An older `tp` on the same host
refuses a registry holding `[launch]`.
