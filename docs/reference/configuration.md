# Configuration

Every setting, its environment variable and its default.

## Configuration

Settings resolve **flag, then `TP_*` variable, then `.plan/config.toml`, then default**. `.plan/`
is found by walking up from the current directory, or named with `--root` / `TP_ROOT`, or with
`--project` / `TP_PROJECT` for a registered project. A `TP_*` variable set to the empty string
counts as unset, for every setting: `TP_PROJECT=` beside `--root` is not a clash, and
`TP_VERBOSE=` is not an invalid boolean.

| Setting | Variable | Default | Meaning |
| --- | --- | --- | --- |
| `--json` | `TP_JSON` | off | JSON output |
| `--full` | `TP_FULL` | off | Whole task objects in JSON, as 0.9.0 printed them, in place of lean ones |
| `--quiet` | `TP_QUIET` | off | Print only ids and essentials |
| `--root PATH` | `TP_ROOT` | found | Repo root holding `.plan/` |
| `--project NAME` | `TP_PROJECT` | none | Registered project whose store to use, in place of `--root` |
| `--icons NAME` | `TP_ICONS` | `unicode` | Glyphs the terminal's font has: `unicode`, `nerd` (a [Nerd Font](https://www.nerdfonts.com)) or `ascii` |
| `--lines` | `TP_TREE_LINES` | off | Draw `tp tree`'s branches, in the glyphs of `--icons` |
| `actor` | `TP_ACTOR` | `agent` | Recorded on every event |
| `prefix` / `milestone_prefix` / `checkpoint_prefix` / `doc_prefix` / `run_prefix` | `TP_PREFIX`, ... | `T` / `M` / `C` / `D` / `R` | Id prefixes |
| `verify_timeout` | `TP_VERIFY_TIMEOUT` | `600` | Seconds; `--timeout` overrides one run |
| `verify_shell` | `TP_VERIFY_SHELL` | `bash` | Verify runs as `<shell> -c CMD` from the repo root |
| `require_verify` | `TP_REQUIRE_VERIFY` | `true` | Tasks, bugs and milestones need a verify command; chores never do |
| `require_parent` | `TP_REQUIRE_PARENT` | `off` | `new` refuses a new task with no milestone; `all` also makes `tp next` and `tp start` refuse (`E_UNRECONCILED`) while open orphans exist; see [Requiring a milestone](store.md#requiring-a-milestone) |
| `allow_skip_verify` | `TP_ALLOW_SKIP_VERIFY` | `true` | Set `false` for unattended runs |
| `max_stop_blocks` | `TP_MAX_STOP_BLOCKS` | `5` | Consecutive stops the Stop hook may block; `0` disables it |
| `lock_timeout` | `TP_LOCK_TIMEOUT` | `10` | Seconds to wait for another writer |
| `board_file` | `TP_BOARD_FILE` | off | Board kept in sync with the store, e.g. `TODO.md` |
| `board_notes` | `TP_BOARD_NOTES` | `last` | Notes on that board: `all`, `last` (three) or `none` |
| `approve_requires_tty` | `TP_APPROVE_REQUIRES_TTY` | `true` | `tp approve`, and undoing a checkpoint, need a terminal |
| `commit_trailer` | `TP_COMMIT_TRAILER` | `Task` | Trailer naming a task in a commit message |
| `main_ref` | `TP_MAIN_REF` | `main` | Where `merged_in` and `tp check --commits` look for a task's work |
| `verify_output` | `TP_VERIFY_OUTPUT` | `store` | Where verify output is kept: `store`, `local` (`.plan/.verify/`) or `none` |
| `claude_instructions_file` | `TP_CLAUDE_INSTRUCTIONS_FILE` | `CLAUDE.md` | Where `tp init --claude` writes its snippet |
| `claude_settings_file` | `TP_CLAUDE_SETTINGS_FILE` | `.claude/settings.json` | Where it merges env, permissions and hooks |
| `claude_stop_hook` | `TP_CLAUDE_STOP_HOOK` | `true` | Whether it adds tp's Stop hook |
| `claude_loop_script` | `TP_CLAUDE_LOOP_SCRIPT` | `true` | Whether it writes `scripts/tp-loop.sh` |
| `claude_skill_scope` | `TP_CLAUDE_SKILL_SCOPE` | `project` | Where it writes the skill: `project` (the repo) or `user` (once per host) |
| `min_tp_version` | `TP_MIN_TP_VERSION` | off | The oldest `tp` that may write to the store, e.g. `"0.3.0"` |
| `path_rules` | — | none | `[[path_rules]]` tables: `glob`, `action` (`protect` or `tag`), `tag` |
| `brief_max_chars` | `TP_BRIEF_MAX_CHARS` | `40000` | Cap on the text `tp brief` includes; `--max-chars` overrides one run |
| `checkpoint_after_tags` | `TP_CHECKPOINT_AFTER_TAGS` | empty | Tags whose work needs a checkpoint after it |
| `auto_checkpoint` | `TP_AUTO_CHECKPOINT` | `false` | `tp done` adds that checkpoint when the path rules make a task sensitive |
| `branch_template` | `TP_BRANCH_TEMPLATE` | `task/{id}-{slug}` | Branch `tp start --branch` creates |
| `plan_commit_template` | `TP_PLAN_COMMIT_TEMPLATE` | `chore(plan): close {id}` | Subject of the `--commit-plan` commit |
| `preflight` | `TP_PREFLIGHT` | empty | The project's own `tp preflight` commands |
| `preflight_on_start` | `TP_PREFLIGHT_ON_START` | `false` | `tp start` runs the preflight first |
| `preflight_allow_main` | `TP_PREFLIGHT_ALLOW_MAIN` | `false` | The preflight passes on `main_ref` |
| `stats_meta_keys` | `TP_STATS_META_KEYS` | empty | Numeric `meta` keys `tp stats` sums |
| `visibility` | `TP_VISIBILITY` | `public` | `private` lets this store name private projects; see [Projects on this host](projects.md#projects-on-this-host) |
| `max_rounds` | `TP_MAX_ROUNDS` | `0` | Block a task once `tp done` has refused it this many times on its merits; `0` is off |
| `signoff_rules` | — | none | `[[signoff_rules]]` tables: `tag`, `roles` |
| `features` | `TP_FEATURES` | empty | Kept by `tp`: the registered features the data uses. Never set it by hand |

On Windows, `bash` on PATH may be WSL's launcher rather than Git Bash; point `verify_shell` at the
one you want.
