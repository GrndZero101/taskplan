# Steps for a person — writing the owner's tasks so they are quick to do: Design

Nov 30, 2026 · @owner · for 0.5.0 · piece 1 of 4 (then cancelled dependencies, the tree, the TUI)

## Why

In an agentic workflow the owner is the bottleneck: every checkpoint, decision and operator task
waits on them. Today the agent writes those tasks as titles and acceptance criteria — auth C-0005
"the auth service's secrets in 1Password" has no description at all, so the owner must work out from
the repo which values, which vault, and how. The fix is in how the agent writes them: every step the
owner must take is spelled out, with commands ready to paste.

**Goal:** a person's task is doable without opening anything but the task.
**Non-goals:** a new field or schema; rendering in a TUI (piece 4); `owner` (piece 3).
**Anti-goal:** a format so heavy the agent skips it, or that makes small tasks long.

## Approaches

1. **Convention in the skill, a `tp check` warning, markdown in `tp show`** — chosen. No schema
   change; works in every store at once after `tp init --claude --update`.
2. A structured `steps:` field (list of `{text, command, url}`). Machine-readable for the TUI,
   but a schema change, a store feature, and a rigid shape for what is often prose. Rejected; the
   TUI can find code blocks and links in markdown.
3. Skill text only. Cheapest, but nothing reminds the agent. Rejected.

## Design

**The format**, in the task's description (the skill gives it as a template):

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
tp approve C-0005 --note "both items created"
```

Sources: <the 1Password CLI `item create` reference page> (checked 2026-11-30)
````

**Skill rules** (new section "Writing a person's task" in `assets/SKILL.md`, one line in
`assets/claude-snippet.txt`):

- Do everything up to the person's step first: scripts written, values filled in, checks tested.
  The person does only what needs them — credentials, hardware, a judgement.
- Commands are complete and copy-pasteable, one per block, with real values; only what the person
  alone knows is a `<PLACEHOLDER>`. A GUI or web step is a numbered click path with the URL.
- Check every step that uses a tool or service outside the repo — a vendor CLI's flags, a cloud
  console's click path, a web UI's menus — against its current documentation before writing it
  down: the docs tools the session has (context7 or a vendor's docs server), else a web search
  and the vendor's own pages. CLIs rename flags and consoles move menus; a step from memory that
  no longer matches is worse than none, because the person trusts it. List the pages used under
  `Sources:` with the date checked, so a stale step can be traced and rechecked. Steps inside the
  repo (its own scripts and commands) are checked by running them, not by research.
- When the agent can check the outcome, that check is the task's `verify`, so `tp approve`
  proves it.
- Never ask the person to paste a secret into a note, a file or a chat.
- Say what it unblocks and roughly how long it takes. A decision task (`--needs-decision`) states
  the options and the agent's recommendation instead of steps.
- Bring an existing person's task up to this shape when touching it.

**`tp check` warning `no-steps`:** an open checkpoint whose description has no `### Steps`
heading (any level from `##`). A warning, as wait warnings are: reported in `data.warnings` and on
stderr, exit 0. `tp add` and `tp edit` of such a checkpoint print the same warning. Piece 3 extends
it to tasks with `owner: human`.

**`tp show` renders the description as markdown** (rich `Markdown`) in text mode, so code blocks
and click paths read as they will in the TUI. JSON output is unchanged.

## Left to the builder

The warning's exact message; where the template sits in the skill; tests following the existing
suites.
