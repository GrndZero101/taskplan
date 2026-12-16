# The owner: their tasks, checkpoints, questions and decisions

## The owner's tasks, focus and the tree

A task only the owner can do — plug something in, decide, sign in somewhere — is theirs: add it with
`--owner human` (or `tp task edit ID --owner human` when you find one), and write it as a runbook
(below). `tp task next` never hands you such a task. `tp mine` lists everything waiting on the
owner, ranked by what it frees; `tp plan unlock M-ID` shows what stands between a milestone and
done, across projects; `tp tree` shows every milestone, its health and who holds each task. A
focused milestone (`★ focus` in the tree, "### Focus" in the session brief) is the owner's signal of
what they want finished: `tp task next` offers its work before other work of the same priority. It
orders, and never limits what you may start.

When `tp task start`, `tp task done` or `tp task approve` refuses with `E_DEPS_NOT_DONE`,
`details.frontier` says what the whole chain is waiting on: `agent` ids are work you can take now;
`yours` (named from the owner's side) are the owner's, so say they wait on them and don't route
around them; and `blocked`, `stuck` and `held` need unblocking, a fix for a cancelled dependency, or
another project's work.

## Checkpoints

A checkpoint (`C-0001`, kind `checkpoint`) is where the run stops until the owner has reviewed it.
A project may require a checkpoint after work carrying some tags: `tp store check` reports
`missing-checkpoint`, and when planning such work, add the checkpoint after its milestone yourself
(`tp task add "Review ..." --kind checkpoint --dep M-ID`). `tp task done` may add one itself
(`added_checkpoint` in its output).

## Writing a person's task

The owner is the slowest step in an agentic workflow, so make their tasks quick to do. A
checkpoint, or any task only a person can do, is a runbook in its description: someone should be
able to finish it without opening anything but the task. Use this shape:

````markdown
**Unblocks:** T-0040 first start → 6 more · **Time:** ~10 min
**You need:** 1Password desktop, signed in to the Team vault

### Steps
1. Create the signing key:
   ```bash
   op item create --vault Team --category password --title "auth/secret-key"
   ```
2. In the 1Password app: **Team → auth/secret-key → Share → Service account "auth"**

### Done when
- `op item get auth/secret-key --vault Team --fields password` prints a value

### Report back
```bash
tp task approve C-0005 --note "both items created"
```

Sources: <the vendor's reference page for each external step> (checked YYYY-MM-DD)
````

- **Do everything up to the person's step first.** Write the scripts, fill in the values, test
  what you can. The person does only what needs them: credentials, hardware, a judgement.
- **Commands are complete and copy-pasteable**, one per block, with real values. Only what the
  person alone knows is a `<PLACEHOLDER>`. A GUI or web step is a numbered click path,
  **Settings → Admin → …**, with the URL to start from.
- **Every code block names its language** on its opening fence: ` ```bash `, ` ```powershell `,
  ` ```python `, ` ```sql `, ` ```yaml `, whichever the block is. `tp ui` highlights a block only
  when its fence names one, and the tag tells the person which shell to paste it into. A block
  for a person on Windows is `powershell`; one for macOS or Linux is `bash`. Output to compare
  against, or a file's contents in no particular language, is ` ```text `.
- **Check every external step against current documentation before writing it.** A vendor CLI's
  flags, a cloud console's click path and a web UI's menus all change; a step from memory that no
  longer matches is worse than none, because the person trusts it. Use the docs tools this
  session has (context7, a vendor's docs server) first, else a web search and the vendor's own
  pages, and list what you used under `Sources:` with the date checked. Steps inside the repo,
  its own scripts and commands, are checked by running them instead.
- **When you can check the outcome, make that check the task's verify**
  (`tp task edit C-ID --verify "..."`), so `tp task approve` proves the step worked.
- **Never ask the person to paste a secret** into a note, a file or the chat.
- **Say what it unblocks and roughly how long it takes**, so the owner can pick the cheap,
  high-value ones first.
- **A decision** is recorded with `tp question ask ... --option`, not written as a person's task: it
  gives the options, what each costs, and your recommendation, instead of steps (see Decisions).
- **Bring an older person's task up to this shape** whenever you touch it.

`tp store check`, `tp task add` and `tp task edit` warn `no-steps` for an open checkpoint, or an
open task of the owner's, with no `### Steps` heading. The warning never fails a command; fix it
with `tp task edit C-ID --desc-file steps.md`.

## Questions

When you genuinely cannot proceed without the answer, `tp question ask` first, then
`tp task block ID --needs-decision --reason "..."` and move to `tp task next --start --brief`. Never
unblock such a task yourself; it waits for `tp question answer`. When the owner answers in an
attended session, record it: `tp question answer ID N "their answer"`. When the question is a choice
between a few options, make it a decision (below).

## Decisions

A decision is a question with two or three options, on any task or milestone. The owner can pick
one, take your recommendation, or hand it back to you, from the CLI, `tp ui` (the Decisions tab,
`n`) or a chat.

**When to record one.** Any choice the owner should get a say in, but where you have a sensible
default: an API shape, an order of work, a trade-off of cost against risk. One choice per decision.

**Provisional or blocking.** A decision is provisional by default: you proceed on your
recommendation, which is in force until the owner settles it. If the owner later picks another
option on finished work, `tp` adds a rework task for it (`rework` in the JSON). Use `--blocking`
only when no option is safe to build on yet; it blocks the item until the decision is settled, and
needs no recommendation.

```bash
tp question ask T-0012 "Which session store?" \
  --option "Redis: a new service to run" \
  --option "Postgres table: one migration, slower under load" \
  --recommend b --context "Sessions are read on every request; we expect ~50 rps."
```

**Writing options.** Each `--option` is `label: cost`, keyed `a`, `b`, `c` in order. The cost names
what changes and what it takes. Never two options that differ only in wording. Recommend unless you
are genuinely unsure, and then use `--blocking`. `--context` is the few lines the owner needs to
choose, not the history.

**Serving decisions as multiple choice.** When the owner asks for their decisions, or, unprompted,
when a blocking decision holds work (at session start, or when `tp task next` has nothing ready):

1. Read them: `tp question decisions --json` (`--all-projects` across the registry). Blocking ones
   come first, then those whose settling frees the most.

2. Ask up to four per prompt. Each question carries the decision's context. Its options are the
   decision's, recommended one first and labelled `(Recommended)`, each with its cost as the
   description, then a last option, "Let the agent decide". The prompt's own free-text answer is a
   custom answer.

3. Record exactly what the owner chose:
   - an option: `tp question decide ID N KEY`
   - "(Recommended)" chosen: `tp question decide ID N --recommended`
   - "Let the agent decide": `tp question decide ID N --agent`
   - free text: `tp question answer ID N "their words"`

   Several chosen the same way settle in one call, all or none:
   `tp question decide T-0012:1 M-0004:all --recommended` (`ID:all` is every decision on ID still
   waiting on the owner; a key such as `b` after the targets applies to each). A bad target
   settles nothing, and the error names it in `details.target`.

4. Report what each settled, unblocked (`unblocked`) or created as rework (`rework`).

**Settling one handed to you.** A decision the owner hands to you
(`tp question decide ID N --agent`) is yours to settle: `tp question decide ID N KEY --note "why"`.
`tp task done` refuses the item while one is unsettled (`E_OPEN_DECISION`). Otherwise, never settle
a decision yourself: record only what the owner chose, in that session.
