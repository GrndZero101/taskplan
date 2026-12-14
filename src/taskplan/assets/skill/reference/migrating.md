# Moving a project to the new command names

`tp`'s verbs now sit in groups: the top-level `next` is now `tp task next`, `ask` is
`tp question ask`, `check` is `tp store check`, and so on. The old names still run as hidden
aliases, each logging one deprecation line to stderr, so nothing breaks at once. But a project's
own files keep teaching the old forms until someone moves them. Do it when the session brief
says "old tp command names left in this project's files", or when the owner asks.

## Steps

1. Start from a clean tree on a branch of its own, as for any change.

2. Refresh tp's own files to this version:

   ```bash
   tp init --claude --refresh
   ```

   This rewrites the skill and tp's marked block in the instructions file, and adds any missing
   deny rules to the settings file. It touches nothing outside them.

3. List what is left:

   ```bash
   tp store old-names
   ```

   Each line reads `path:line: old -> new`. It reads the instructions files (`CLAUDE.md`,
   `AGENTS.md`), `.claude/` and `scripts/`, and every task's stored verify command. tp's own
   marked block and its deny rules are skipped: refresh owns those.

4. Fix each hit where it is:
   - **A file:** replace the old form with the new one the line names. Change only the command
     name; keep its arguments and flags.
   - **`T-0001 verify:1`:** a task's stored verify command. Rewrite it with
     `tp task edit T-0001 --verify "..."`, the whole command with only the name changed. A
     done task's counts too; editing it changes nothing but the stored text.
   - **`scripts/tp-loop.sh`:** `tp init --claude` wrote it once and marked it "edit freely", so
     refresh never touches it. Either fix its lines by hand, or, if it was never edited, delete
     it and run `tp init --claude --refresh` again, which writes the current one in its place.

5. Run `tp store old-names` again. Repeat step 4 until it prints
   `No old command names in this project's files.` (with `--json`, `data` is `[]`).

6. Commit the files and `.plan/` together, e.g.
   `git commit -m "chore: move to tp's grouped command names"`, then finish the branch as the
   project's git rules say.

## Never

- Never edit `.plan/*.jsonl` to fix a verify command: use `tp task edit ID --verify`.
- Never remove a deny rule because it names an old form: the old names still run while the
  aliases live, so their deny rules must stay.
- Never rewrite text inside tp's marked block by hand: the next refresh would overwrite it.
  Refresh writes the new names there for you.
