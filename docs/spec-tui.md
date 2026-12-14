# The TUI — acting on what waits on you, across every project: Implementation Spec

Dec 2, 2026 · @owner · next release (combined) · piece 4 of 4

Keys today: [The TUI reference](reference/tui.md#the-tui-tp-ui) · what changed:
[tabs spec](spec-tui-tabs.md) §12.

Pieces 1 (steps for a person), 2 (cancelled dependencies) and 3 (tree, focus, owner, `tp mine`)
are merged. This piece is the last of the four; after it the version is bumped once and the
compatibility rows are written for the whole release (not part of this spec's work).

## 1. Why

In agentic runs the owner is the bottleneck: checkpoints wait for approval, questions wait for
answers, `stuck` tasks wait for a dependency fix, and each of these sits in a different project.
`tp mine --all-projects` already lists them; acting on each means a separate command, typed with a
qualified id, in the right directory. The TUI puts the queue on one screen and turns each act into
a keypress, so the owner can clear what blocks the agents in a few minutes and get back to them.

**How it is used, first:** open, work down the queue, quit. Later, probably, left open all day
beside the agent sessions with live updates as stores change (section 9). Nothing in this design
may make the second harder.

### Goals

1. `tp ui`: a full-screen Textual app whose home screen is the owner's queue across every
   registered project — the data of `tp mine --all-projects`.
2. A detail pane for the selected item: description (with piece 1's steps), open questions, what
   it frees, its milestone, and **the equivalent CLI command** for the selected action.
3. A per-project tree screen — the data of `tp tree` for that project.
4. Human actions by keypress: approve, finish the owner's own task (done), answer, focus/unfocus,
   set priority, unblock, add a note, fix a dependency on a cancelled task.
5. Launches: a terminal at the project (`t`), a link from the task in a browser (`o`), `claude` in
   the project on the task (`A c`, the agent menu), copy (`y`). These work over ssh and inside tmux.
6. `tp open`: the CLI command for every launch.
7. **CLI parity, enforced by a test**: every TUI action is a real CLI command, and the TUI shows it.

### Non-goals

- Live refresh / a file watcher (section 9). Data is read at start, after each action for the
  project acted on, and on `r`.
- Creating tasks, editing titles, descriptions or other fields beyond those listed; a generic form
  system. The structure should allow a full editor later, but none is built now.
- Agent-side actions: `start`, `block`, `cancel`, and `done` on an agent's task. The TUI is for
  "all things human".
- `tp tree --all-projects`, an HTML page.
- Running anything taken from task text.

### Anti-goals (a failure even if every feature works)

- **The TUI can do something the CLI cannot.** The owner's hard rule: the TUI may do less, never
  more.
- **Text from a task reaches a command line.** Titles, descriptions and links are data; only the
  qualified id, project root and a link the owner picked (as a single argv element, http/https
  only) are passed to a launched program, never through a shell.
- **The screen freezes.** `tp approve` runs the checkpoint's verify command, which can take a
  while; it runs in a worker, with its output shown.
- **Unusable over ssh + tmux on a console.** No mouse needed, no reliance on a local display.

## 2. Constraints

- Optional extra `taskplan[tui]`, adding `textual`. `tp ui` without it refuses with `E_USAGE`
  naming the fix (`uv tool install 'taskplan[tui]'`, or the `pip` equivalent). Nothing outside
  the TUI's own modules imports `textual`.
- Windows native and POSIX, as everything else (`CLAUDE.md`, Portability). Launches are exec lists,
  never `shell=True`.
- Logging never writes to the screen while the app runs (python-tui skill: log to a file or the
  Textual console).
- The project's rules: one responsibility per module, handlers that unpack and delegate to plain
  functions, Pilot tests, and the sanctioned patch `<module>.run_screen` for the command's
  end-to-end test (`.claude/rules/cli-typer.md`).

## 3. Approaches

1. **A shared action layer — chosen** (the owner's decision, 2026-11-30, confirmed 2026-12-02). Each
   human action is a typed request with one function; the CLI commands and the TUI both call it.
   Each request renders its own CLI argv; the TUI shows it, and the parity test parses it with the
   real CLI. Cost: rewiring about nine commands onto the layer; the functions beneath
   (`gate.complete`, `lifecycle`, `questions`, `focusing`, `editing`) are unchanged.
2. **The TUI runs `tp … --json` as a subprocess per action.** Rejected: process start-up per key,
   errors via parsed JSON, and `tp approve` would see no terminal and refuse.
3. **The TUI invokes the typer app in-process with an argv.** Rejected: capturing output meant for
   stdout while Textual owns the screen is fragile and hard to debug.

## 4. The action layer

`actions.py` (split if it grows past the module rules): one frozen dataclass per request, one
function per request taking the store/registry it needs and returning a typed result (the task
after the change, or for `open` the argv that ran).

| Request | Fields | CLI it renders | Calls |
| --- | --- | --- | --- |
| `Approve` | `task`, `note?` | `tp approve ID [--note N]` | `gate.complete` (with `DoneRequest`) |
| `Done` | `task` | `tp done ID` | `gate.complete` (with `DoneRequest`) |
| `Answer` | `task`, `number`, `text` | `tp answer ID N TEXT` | `questions.answer` |
| `Focus` / `Unfocus` | `ids` | `tp focus ID…` / `tp unfocus ID…` | `focusing` |
| `SetPriority` | `task`, `priority` 0–3 | `tp edit ID --priority N` | `editing.apply_edit` |
| `Unblock` | `task` | `tp unblock ID` | `lifecycle.unblock` |
| `AddNote` | `task`, `text` | `tp note ID TEXT` | `lifecycle.add_note` |
| `FixDependency` | `task`, `remove`, `add` | `tp edit ID --rm-dep X [--add-dep Y…]` | `editing.apply_edit` |
| `Open` | `task`, `target`, `link?` | `tp open ID --terminal\|--browser\|--claude [--link N]` | `launching` (section 6) |

- The **subject** ids are qualified (`devbox:C-0003`) in every request and every rendered argv,
  so a copied command works from any directory. Dependency values (`--rm-dep`, `--add-dep`) stay
  bare: they name tasks in the subject's store, as `replacing.fix_text` renders them.
- `tp focus` / `tp unfocus` gain qualified ids, through the same `options.qualify_subject` callback
  `TaskIdArg` uses; ids naming two different projects in one call are refused (`E_USAGE`, "focus
  one project at a time"). Bare ids behave exactly as today. *(Builder check; our call.)*
- The terminal check `approve_command` makes today (`at_terminal`, `approve_requires_tty`) moves
  into the `Approve` function, so it holds for every caller; the TUI is a terminal, so it passes.
  The rendered argv is a `list[str]`; for display it is joined with quoting appropriate to the
  platform.
- Each request type has a method `argv() -> list[str]`; there is no other way to produce the
  displayed command.
- `Done` is `tp done` unchanged: the CLI keeps it for every task, as today; only the TUI limits
  `d` to the owner's own tasks. *(Owner's decision, 2026-12-02.)*
- The CLI commands listed are rewired: parse options, build the request, call the function, emit.
  Their behaviour, output and errors are unchanged — the existing tests are the guard.
- `FixDependency` offers exactly the fixes `replacing.fix_text` describes: with `replaced_by`, swap
  the cancelled dependency for its replacements; without, drop it. ("Cancel this task too" stays a
  CLI-only choice: cancel is an agent-side action here.)

**Parity test.** A table in the TUI maps each key binding to a request type. The test asserts:
every bound action has a request type; for a sample of each type, `argv()` parses against the real
typer app (click's `make_context` on the resolved subcommand, no execution), resolving to the
command the request calls. A TUI action with no real CLI command fails the build.

## 5. Screens and keys

> **Superseded in part.** The screens are now Projects (home), Project, Unlock and Mine: this
> section's home queue is the Mine screen (`m`), and the Project screen, opened by Enter, replaces
> the tree screen below. `docs/spec-tui-drilldown.md` sections 4 and 4.5 give the screens and the
> keys `U`, `m`, Enter, Tab and Escape; the action keys here are unchanged.

### Home: the queue

The data of `queue.build_queue` across the registry (`board.open_projects`), exactly as
`tp mine --all-projects`: "Yours now" first, "Coming up" second. A project that cannot be read
(`board.ClosedProject`) is shown as a row with its error in a third section, "Unreadable".
`tp ui --group G` (repeatable) narrows to groups, as `tp mine --all-projects --group` does, with the
same refusal of `--project`/`--root` beside it. *(Builder check; our call.)* Selecting a row fills
the detail pane.

```text
┌ Yours now ─────────────────────────────────────┬ devbox:C-0003 ────────────────┐
│ devbox:C-0003    Server ready    approve  ⇢9   │ H1 Owner: server is ready     │
│ devbox:T-0009    Docker inside?  answer   ⇢1   │ Steps: 1. ssh server …        │
│ platform:T-0053  Rotate root     do       ⇢2   │ Frees 9 · M-0003              │
├ Coming up ─────────────────────────────────────┤                               │
│ devbox:C-0007    waits on T-0041 (agent)       │ $ tp approve devbox:C-0003    │
└────────────────────────────────────────────────┴───────────────────────────────┘
 a approve  n answer  N note  u unblock  f focus  p priority  x fix dep
 t term  o open  c claude  y copy  T tree  r reload  ? help  q quit
```

### Project tree

*Now the Project screen; see `docs/spec-tui-drilldown.md` section 4.2.*

`T` opens the selected item's project as `tree.build_tree` builds it, done work folded as `tp tree`
folds it; Escape returns. The same action keys work on a selected tree row; the detail pane is the
same widget.

### Keys and inputs

| Key | Action | Input |
| --- | --- | --- |
| `a` | approve | confirmation showing the command (Enter runs, Escape cancels); runs in a worker; verify output shown, a failure leaves the item in place with the output |
| `d` | done — only on a task whose effective owner is `human` (not a checkpoint: that is `a`) | as `a`: confirmation, worker, verify output |
| `n` | answer | picks the open question if several; a text input |
| `N` | add a note | a text input |
| `u` | unblock | confirmation |
| `f` | focus / unfocus the selected milestone (or the item's milestone) | none |
| `p` | priority | then `0`–`3` |
| `x` | fix a dependency on a cancelled task | a short list of the fixes from section 4 |
| `t` / `o` / `A c` | launch (section 6) | `o` picks a link when the task has several |
| `y` | copy the qualified id; `Y` copies the equivalent command | none |
| `r` | reload every project | none |
| `T` | tree of the item's project | none |

The drill-down adds `U` (Unlock), `m` (Mine), Enter (open a project), Tab (queue and tree) and
Escape (back), and `T` now opens the Project screen: see `docs/spec-tui-drilldown.md` section 4.5.

A key whose action does not apply to the selected item (approve on a non-checkpoint, answer with
no open question) does nothing but show why in the footer. After an action, only the project acted
on is re-read; `r` re-reads all. A refused action shows the `TpError` message and hint as a
notification; nothing is swallowed.

## 6. Launching: `tp open`

`tp open ID (--terminal | --browser | --claude) [--link N] [--print]`, and the TUI's `t`, `o`, `A c`
through the same `Open` request.

- **Working directory:** the project's root (`registry.entry_root`); a task has no directory of
  its own.
- **Terminal and claude** choose, in order:
  1. the host registry's launcher, if set:

     ```toml
     [launch]
     terminal = ["wezterm", "start", "--cwd", "{cwd}", "--"]
     browser = ["firefox"]
     ```

     `{cwd}` is substituted as a whole argv element; the program (a shell for `--terminal`,
     `claude` and its prompt for `--claude`) is appended after;

  2. inside tmux (`TMUX` set): `tmux new-window -c {cwd}` with the program appended;

  3. otherwise: run inline, in the foreground; the TUI suspends (Textual `App.suspend`) and resumes
     when it exits. Where Textual reports suspend unsupported (`SuspendNotSupported`), the action
     refuses with an error naming the `[launch]` table. Whether that includes Windows native is
     for the builder to establish against the installed Textual.
- **The shell** for `--terminal`: `$SHELL` on POSIX, `%COMSPEC%` on Windows.
- **The claude prompt** is built from the qualified id only: `Work on devbox:T-0041. Run
  \`tp show T-0041\` first.` Nothing from the task's text.
- **Browser:** links are http/https URLs found in the task's description (markdown links and bare
  URLs), numbered in order; `--link N` picks one, default the first; none is an error. With a
  `browser` launcher, it runs with the URL appended. Without one, Python's `webbrowser` is used
  when a display is available; over ssh with no display, the URL is printed (CLI) or shown and
  copied (TUI) instead of failing.
- **`--print`**: write the argv that would run, as JSON with the global `--json`, and run nothing.
  The detail pane shows the same.
- **Copy (`y`, TUI only — not a CLI action, so not under parity):** Textual's OSC 52 clipboard,
  which reaches the local clipboard through ssh and through tmux when tmux has
  `set -g set-clipboard on`; README says so. Locally the text also goes to the platform's
  clipboard command (`tui/clipboard.py`: `wl-copy`, `xclip`, `xsel` or `pbcopy`), so a copy lands
  where tmux drops OSC 52; Windows relies on OSC 52 alone.

**Registry change.** `Registry` gains an optional `launch` table (`terminal`, `browser`, each a
non-empty `list[str]`), validated like the rest. `tp projects` grows no command for it; the table is
edited by hand. `dump_registry` must write it back, so `tp projects add`, `rm` and `base` keep it
(today they rewrite only `version`, `base_env` and `projects`). The registry `version` stays 1: an
older `tp` on the same host rejects the unknown table (`extra="forbid"`), which is acceptable
because a host runs one `tp`. Stated in README's compatibility section.

## 7. Modules

- `actions.py` — requests, their `argv()`, their functions (section 4).
- `launching.py` — link extraction, launcher choice, argv building, running (a runner injected).
- `registry.py` — the `launch` table.
- `commands/open.py` — `tp open`; `commands/ui.py` — `tp ui`, importing the app lazily and
  calling `run_screen` (the sanctioned patch).
- `tui/` — `app.py` (the App and bindings table), `screens.py` (queue, tree), `widgets.py` (detail
  pane, inputs), `data.py` (loading a project snapshot: queue items and tree for one project; the
  function a later watcher calls). Handlers unpack the selection, build a request, and call
  `actions`; no logic in handlers.
- `commands/state.py`, `commands/questions.py`, `commands/focus.py`, `commands/edit.py` — rewired
  onto `actions` for the actions listed.

## 8. Testing

- `actions`: each function against a temp store; each `argv()` against expected lists.
- Parity: section 4.
- `launching`: each tier with an injected environment and runner; no process is started; Windows
  and POSIX shell choice; links with odd markdown; never a shell string.
- TUI: Pilot, headless, against temp stores and a temp registry (`TP_REGISTRY`): the queue renders;
  each key builds the right request (with `actions` functions observed through their results on
  disk, not patched); approve's worker; refusal shown; a broken project row.
- `tp ui` end to end through `main` with `run_screen` patched; without the extra, the refusal.

## 9. Follow-ups (out of scope)

- **Live mode**: a watcher (or polling) over each store's `.plan/` that calls `tui/data.py` for the
  project that changed, and flags new items in "Yours now". The per-project snapshot loader is the
  seam for it.
- Agent-side actions in the TUI, each still behind a CLI command.
- A fuller editor (titles, descriptions, dependencies) on the same action layer.
- `tp tree --all-projects` and an HTML page.

## 10. Left to the builder

Layout proportions, colours, glyphs and the narrow-terminal fallback; the help screen; whether the
detail pane is a side pane or below the list at narrow widths; how quoting for display is done per
platform; the exact Textual widgets; how the claude prompt is worded beyond "id only"; the order of
fields in `tp open --print --json`; test layout, following the existing suites.
