# taskplan

**A task planner your coding agent can't argue with, and a terminal cockpit for the human who owns
the work.** `tp` keeps the plan in `.plan/` beside the code, refuses to close a task until its
verify command passes, and puts every project, everything waiting on you, and every runbook in one
full-screen TUI.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.15+](https://img.shields.io/badge/python-3.15%2B-3776ab.svg)](pyproject.toml)
[![uv](https://img.shields.io/badge/installs%20with-uv-de5fe9.svg)](https://docs.astral.sh/uv/)
[![TUI: Textual](https://img.shields.io/badge/TUI-Textual-5a4fcf.svg)](https://textual.textualize.io/)
[![Claude Code](https://img.shields.io/badge/built%20for-Claude%20Code-d97757.svg)](docs/reference/claude-code.md)

![tp ui on the Projects tab: four projects grouped by layer, each with its progress, what waits on you and its focused milestone](docs/images/tui-projects.svg)

## Install

```bash
uv tool install "taskplan[tui] @ git+https://github.com/GrndZero101/taskplan"
```

Then, in any repository:

```bash
tp init --claude      # .plan/, the git merge driver, and the Claude Code skill, hooks and rules
tp ui                 # the TUI
```

No uv yet? `curl -LsSf https://astral.sh/uv/install.sh | sh` (Windows:
`powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`). Pin a release with
`...taskplan@v0.10.0`, upgrade with `uv tool upgrade taskplan`. More in
[Installing it](docs/reference/install.md).

## Why tp

- **Plans survive the agent.** State lives in `.plan/` and is committed with the code, so it
  outlasts context compaction, `/clear` and a fresh session. A new session resumes the task in
  `doing`, not a guess.
- **Done means verified.** Every task can carry a shell command; `tp task done` reruns it and
  refuses to close the task until it exits 0. Exit 2 and the output tail say why.
- **The owner stays in charge.** Checkpoints wait for a person to approve; tasks marked
  `--owner human` are never handed to an agent; questions and decisions queue up for you instead of
  stopping the run.
- **Agent-shaped I/O.** One small JSON object per command, stable error codes with a `hint` naming
  the fix, and exit codes a loop can branch on.
- **One view of everything.** A registry of every repository on the machine, so `tp ui`, `tp mine`
  and `tp tree --all-projects` see across all of them.

## The loop

```mermaid
flowchart LR
    next["tp task next --start --brief"] --> work["work"]
    work --> verify{"tp task verify ID"}
    verify -- "exit 2: fix it" --> work
    verify -- "exit 0" --> commit["git commit<br/>with tp task trailer ID"]
    commit --> done["tp task done ID --fold-plan"]
    done -- "names the next task" --> next
    done -. "nothing ready: exit 3" .-> owner(["waits on the owner: tp mine"])
```

```bash
tp task add "Auth" --kind milestone
tp task add "Session model" --parent M-0001 --verify "uv run pytest tests/test_session.py -q"
git switch -c feat/sessions               # --fold-plan amends the work commit, so never on main
tp task next --start --brief              # claim the next ready task, print its brief (exit 3: none)
tp task verify T-0001                     # run its verify command (exit 2: it failed)
git commit -am "feat: sessions" -m "$(tp --no-json task trailer T-0001)"
tp task done T-0001 --fold-plan           # verify again, close, fold .plan/ into that commit
```

`tp init --claude` teaches this loop to Claude Code: a skill, a `CLAUDE.md` section, a session
brief on start, and deny rules so the agent can't approve its own checkpoints. See
[The loop](docs/reference/loop.md) and [Claude Code integration](docs/reference/claude-code.md).

## `tp ui`

Five tabs, each a list beside a detail pane, each showing the data of one `tp` command:

| Key | Tab | What it's for |
| --- | --- | --- |
| `1` | **Projects** | Every project's progress, focus and counts, grouped and foldable. `◆` waits on you, `●` agents at work, `✖` stuck, `✓` nothing open. |
| `2` | **Mine** | What waits on you across every project, ordered by how much each frees. |
| `3` | **Project** | One project as one tree: milestones holding their tasks, `★` on the focus. |
| `4` | **Unlock** | The chain of open work beneath a milestone, across projects: what stands between you and it. |
| `5` | **Decisions** | Every decision waiting on you, blocking ones first. |

| **Mine:** a runbook you can copy or send, block by block | **Unlock:** what stands between you and a launch, across projects |
| --- | --- |
| ![The Mine tab with a human task's runbook in the detail pane, each code block under a copy and send bar](docs/images/tui-runbook.svg) | ![The Unlock tab: webapp's launch milestone and the chain of checkpoints and tasks beneath it in platform and api](docs/images/tui-unlock.svg) |
| **Mine:** a checkpoint to approve, with the keys that work on it now | **Project:** one project as a tree, the focused milestone starred |
| ![The Mine tab on a checkpoint awaiting the owner's approval, its action keys listed in the detail pane](docs/images/tui-mine.svg) | ![The platform project's tree: its focused milestone, the tasks left and who holds each](docs/images/tui-project.svg) |

The QoL that makes it a cockpit rather than a viewer:

- **Runbooks you can run.** A task's steps render as markdown; each code block has a `⧉ copy`
  bar. `c j` copies the next block, `c k` the previous,
  `c 1` to `c 9` one by number, and the pane scrolls with you.
- **A shell beside it.** Inside tmux, `t` opens a shell pane next to the TUI, and
  `s j` *sends* the next block straight into it. Work a runbook without leaving
  the keyboard.
- **Copies that reach your clipboard.** OSC 52 carries a copy over ssh, and through tmux with
  `set-clipboard on`; on a local desktop `wl-copy`, `xclip`, `xsel` or `pbcopy` catch it too.
- **Act in place.** Approve, answer, unblock, finish, focus or fix a dependency from the row; the
  action row lists exactly the keys that work on it now, and `Space` says why the others
  wouldn't.
- **Git at a glance.** `S` fetches every project in the background and marks each `↑N`
  ahead, `↓N` behind, `dirty` or `in step`.
- **Find, fold, sort.** `/` narrows any tab as you type, `←`/`→` fold
  groups and milestones, `,` sorts, `v` filters, `Esc` walks back like a
  browser.
- **Two keyboards, one app.** Home-row keys for vim hands; arrows, mouse clicks on every pill and
  chip, and `Ctrl+P` for everyone else. `?` lists every key.
- **Hand a task to Claude.** `A c` starts Claude Code on the selected task.

The full key table and every behaviour: [The TUI](docs/reference/tui.md). The screenshots are
rendered from a throwaway demo by `uv run python tools/tui_screenshots.py`.

## DevOps quality of life

| Feature | What you get | Read more |
| --- | --- | --- |
| **JSON contract** | `--json` (or `TP_JSON=1`): exactly one `{"ok": …}` object on stdout, lean task objects, stable `E_…` codes with a `hint` | [Output](docs/reference/output.md) |
| **Exit codes** | `0` ok · `1` usage · `2` verify failed · `3` nothing ready · `4` not found · `5` store locked | [Output](docs/reference/output.md#output-and-exit-codes) |
| **Verify gates** | A shell command per task, rerun on `done`; the output tail in the error, or kept out of git with `verify_output = "local"` | [Runs](docs/reference/runs.md#verify-output-and-private-data) |
| **Plans in git** | `.plan/` is JSONL with a merge driver, so plans written on parallel branches and worktrees merge cleanly | [Git](docs/reference/git.md#merging-plans) |
| **One commit per task** | `--fold-plan` amends the plan into the work commit; a `Task: T-0001` trailer ties them | [Git](docs/reference/git.md) |
| **Every repo, one registry** | `tp projects add`, then `--project NAME` from anywhere; `sync` fetches all, `refresh` updates every project's Claude setup | [Projects](docs/reference/projects.md) |
| **The owner's queue** | `tp mine` across every project: what you can act on now, what it frees, what's coming | [Views](docs/reference/views.md) |
| **Decisions, not interruptions** | Agents `tp question ask` and carry on; you settle several in one `tp question decide` | [Owner](docs/reference/owner.md) |
| **Checkpoints** | Gates only a person can pass: the agent is denied `tp task approve` | [Owner](docs/reference/owner.md#checkpoints) |
| **Sign-offs** | A task with a sensitive tag closes only once each role the project names has signed it off, never by its own worker | [Sign-offs](docs/reference/tasks.md#sign-offs) |
| **Runs** | What an unattended stretch did, as a review page | [Runs](docs/reference/runs.md) |
| **Readable export** | `tp store export plan -o PLAN.md` renders the plan for humans and PRs | [Commands](docs/reference/commands.md) |
| **Config three ways** | Flag, `TP_*` variable or `.plan/config.toml`, in that order | [Configuration](docs/reference/configuration.md) |
| **Shell completion** | bash, zsh, fish and PowerShell | [Completion](docs/reference/output.md#shell-completion) |
| **Your font, your glyphs** | `--icons nerd`, `unicode` or `ascii`; `--lines` draws the tree | [Commands](docs/reference/commands.md) |

## Documentation

| Page | What it covers |
| --- | --- |
| [The loop](docs/reference/loop.md) | How an agent works through a plan, one task at a time. |
| [Commands](docs/reference/commands.md) | Every `tp` command and what it is for. |
| [The store](docs/reference/store.md) | What `.plan/` holds, store features, parking, requiring a milestone. |
| [Tree, focus and the owner's queue](docs/reference/views.md) | The read-only views of a plan. |
| [The TUI](docs/reference/tui.md) | Every tab, key and behaviour of `tp ui`. |
| [What a task carries](docs/reference/tasks.md) | Refs, briefs, path rules, sign-offs and fix rounds. |
| [The owner](docs/reference/owner.md) | Questions, decisions and checkpoints. |
| [Runs, measures and verify output](docs/reference/runs.md) | What an unattended stretch did, and what verify printed. |
| [Git](docs/reference/git.md) | Branches, plan commits and merging plans. |
| [Projects on this host](docs/reference/projects.md) | One registry, many repositories. |
| [Output, exit codes and completion](docs/reference/output.md) | The JSON contract and the exit codes. |
| [Configuration](docs/reference/configuration.md) | Every setting, its variable and its default. |
| [Claude Code integration](docs/reference/claude-code.md) | What `tp init --claude` sets up; upgrading to 0.10.0. |
| [Installing it](docs/reference/install.md) | PATH, upgrades and uninstalling. |

## Contributing

taskplan is built to the rules in [CLAUDE.md](CLAUDE.md): every rule exists so a human or an agent
can stop the program and inspect it, and a `prek` gate enforces them. Setting up, the checks,
releasing and template updates: [docs/development.md](docs/development.md).

## License

[MIT](LICENSE)
