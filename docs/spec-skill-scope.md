# Skill scope — one taskplan skill per host: Implementation Spec

Dec 5, 2026 · @owner · 0.5.1

## Why

`tp` is installed once per host (`uv tool install`), but `tp init --claude` writes the skill into
every repo. Each release leaves every repo's copy stale at once (nine on release of 0.5.0), and each
needs its own refresh and commit. The skill should follow the installed `tp`, as the registry does.

## Goals, non-goals

- Goal: `tp init --claude --scope user|project` chooses where the skill goes, as Claude Code's own
  `--scope` does. With `user`, one copy per host, refreshed once.
- Non-goal: moving hooks, permissions, env vars or the instructions block. They stay per project:
  hooks at user level would fire in repos without a plan.
- Non-goal: a `local` scope. Claude Code has no local skill directory.
- Anti-goal: changing anything for an existing install or a template user who passes nothing.

## Approaches

1. **Saved per-project setting, default `project`** — chosen. Explicit, like the other `claude_*`
   choices; no change for anyone who does not ask.
2. Default `user` — rejected: silently changes every other user's setup.
3. Infer the scope from which copy exists — rejected: implicit, and ambiguous when both exist.

## Design

- **Flag.** `--scope [user|project]` on `tp init`, an integration flag like `--instructions-file`:
  it needs `--claude` or `--refresh`, and is saved as `claude_skill_scope` in `.plan/config.toml`.
  `project` is the default and, like every default, is removed from the file rather than written.
- **Where `user` writes.** `<claude config dir>/skills/taskplan/SKILL.md`, the config dir being
  `$CLAUDE_CONFIG_DIR` when set, else `~/.claude`. The directory is injected as a parameter
  (default from the environment) so tests use `tmp_path`.
- **Switching to `user`.** Writes the user copy and deletes the repo's
  `.claude/skills/taskplan/SKILL.md` (and the emptied `taskplan/` directory), left uncommitted.
  Reported in the result as `removed`. Switching back to `project` writes the repo copy and leaves
  the user copy alone: other repos may use it.
- **Refresh.** `--refresh` in a `user`-scope repo rewrites the user copy; every `user`-scope repo
  on the host is then current.
- **Staleness.** The SessionStart hook compares the copy the repo's scope names. A missing user
  copy in a `user`-scope repo counts as stale, so the hook says to refresh.
- **Wording.** The skill's description says it applies in a repository with a `.plan/` directory.
  The instructions block says "see the taskplan skill" rather than a path.
- **Compatibility.** `claude_skill_scope` is a setting, so an older `tp` refuses a `config.toml`
  naming it; README gets a row. A `project`-scope repo never names it.
- **Docs.** README's Claude Code section names the flag; `tp init --help` shows it.

## Left to the builder

Module placement (a small `skill_scope.py` if `claude_setup.py` grows past its one job), naming of
the result field, test layout.
