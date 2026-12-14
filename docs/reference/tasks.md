# What a task carries

Refs, briefs, path rules, sign-offs and fix rounds.

## Refs to the repository's docs

`docs` links a task to tp's own documents in `.plan/docs/`. `refs` points it at the repository's
files, such as the design docs a step implements: a path relative to the repository root, with an
optional `#anchor`.

```bash
tp add "FIFO matching" --ref docs/04-design.md#fifo --ref src/match.py --verify "..."
tp edit T-0007 --add-ref docs/05-tests.md#fixtures --rm-ref src/match.py
```

A ref is stored with `/` separators on every platform, so `--ref docs\04-design.md` on Windows
is stored as `docs/04-design.md`; `refs:` in `tp add --from-file` takes the same list. `tp check`
reports a ref whose file does not exist, one that leaves the repository, and an anchor into a
markdown file that matches none of its headings as GitHub slugs them (`## FIFO matching` is
`#fifo-matching`, a second one `#fifo-matching-1`) or an explicit `id` anchor. Anchors into other
files, such as `#L10` into source, are not checked. `tp show`, task export and the SessionStart
brief's doing task list them.

## Briefs

`tp brief ID` prints, in one output, what an agent starting the task would otherwise gather by
opening every ref: the task as `tp show` gives it (as `tp show --blind` with `--blind`); for each
ref to a markdown file with an anchor, the text of that section, from its heading to the next
heading of the same or a higher level (headings in code fences do not count); for a ref to a
markdown file without an anchor, the whole file; for any other file or a directory, its path under
"Also read"; the body of each linked tp doc; and one line per done dependency with its `merged_in`.
`--with-parent` adds the milestone's refs.

`--max-chars N` (default: the setting `brief_max_chars`, 40000) caps the included sections and doc
bodies together. Over budget, the longest is cut first, at a line boundary, with
`[cut: N characters; read PATH#anchor]` in its place; the same store gives the same brief. A ref
`tp check` would report appears as an error line, and the command still exits 0. JSON:
`{task, sections: [{ref, path, anchor, heading, text, cut_chars}], docs: [{id, title, path, text,
cut_chars}], also_read, dependencies: [{id, title, merged_in}], problems: [{ref, message}]}`.

## Path rules

Rules in `.plan/config.toml` say what a task's changed files mean:

```toml
[[path_rules]]
glob = "tests/golden/**"     # fixtures holding agreed expected values
action = "protect"

[[path_rules]]
glob = "src/app/core/**"
action = "tag"
tag = "calc"
```

A task's changes are the files that differ between `git merge-base <main_ref> HEAD` and the working
tree, plus untracked files git does not ignore, minus `.plan/`. Globs are relative to the
repository root, use `/`, and `**` crosses directories; matching is case-insensitive on Windows and
case-sensitive elsewhere, as `pathlib` matches.

On `tp done` of a task, bug or chore, before the verify command runs:

- a changed file matching a `protect` rule refuses the close with `E_PROTECTED_PATH` (exit 1),
  naming each file and its globs, unless the task's `allow_paths` covers it;
- each `tag` rule a changed file matches adds its tag to the task. The JSON output lists the new
  ones in `implied_tags`, and the `done` event records them.

`tp changes ID` lists the changed files and the rules each one matches, and changes nothing. On
`main_ref` itself the list is empty and `note` says so; so `tp done` there applies no rule.
Outside a git repository the rules are skipped, and `tp done` says so in its JSON
(`"path_rules": "skipped: not a git repository"`). With no rules configured no git call is made.
A `main_ref` that does not resolve refuses the close with `E_GIT`. `tp check` reports a rule with an
unknown `action`, or a `tag` rule with no `tag`, and `tp done` refuses while one is there.

A task may be allowed to change protected files: `tp edit ID --allow-path "tests/golden/**"`
(or `--allow-path` on `tp add`, `allow_paths:` in a bulk file), removed with `--rm-allow-path`.
Adding one lifts a protection, so it follows the checkpoint rule: stdin must be a terminal, and
`tp init --claude` denies the agent `Bash(tp edit * --allow-path *)` and
`Bash(tp add * --allow-path *)`. **This is a guardrail, not authentication**, as for checkpoints.

## Sign-offs

A project that wants independent verifiers on sensitive work names, per tag, the roles that must
sign off before a task carrying it closes:

```toml
[[signoff_rules]]
tag = "calc"
roles = ["rederive", "review"]
```

A verifier records its verdict on a doing task with
`tp attest T-0007 --role review --result pass|fail [--note TEXT]`. The sign-off keeps the time, the
actor (`TP_ACTOR`), the role, the result, the note and `head`, HEAD's commit at that moment. The
actor who started the task (the actor of its latest `start` event) cannot sign it off:
`E_SIGNOFF_ACTOR`.

On `tp done` of a task, bug or chore, after the path rules and before the verify command, every
role of every rule whose tag the task carries, counting the tags the path rules imply at that
`tp done`, needs its latest sign-off to be a `pass` that is current: no file outside `.plan/`
differs between its `head` and the working tree. A fix after a review makes the review stale;
committing `.plan/` does not. Otherwise the close is refused with `E_SIGNOFF_MISSING` (exit 1), and
`details.roles` lists each `{role, state}`, the state `missing`, `failed` or `stale`; tags the path
rules implied are recorded on the task even so. A later sign-off from the same role replaces an
earlier one.

`tp show` and task export list sign-offs; `tp show --blind` and the blind brief leave them out, so
one verifier never sees another's verdict. `tp status --json` lists in `awaiting_signoff` the doing
tasks whose verify last passed or never ran but that lack a passing sign-off; it reads no git, so
it cannot see staleness.

**`TP_ACTOR` is set by the caller.** The independence rule keeps an honest workflow script
honest; it proves nothing about who ran the command.

## Fix rounds

`tp done` counts, in the task's `rounds`, each time it is refused on the task's merits: a failing
verify command (exit 2) or a sign-off that failed. A missing or stale sign-off, a usage error and
`tp verify` count nothing, so an agent can iterate with `tp verify` freely. The field is absent
while 0.

With `max_rounds = 2` (default 0, off), the refusal that brings `rounds` to 2 also moves the task to
`blocked` with the reason `failed 2 rounds`, in the same write, and the error's `details` gain
`"blocked": true`. `tp unblock` keeps the count, so the next failure blocks again at once;
`tp unblock ID --reset-rounds` sets it to 0, and follows the checkpoint rule: a person at a
terminal, denied to the agent by `tp init --claude`. `tp reopen` resets it too. `tp show` and task
export show the count.
