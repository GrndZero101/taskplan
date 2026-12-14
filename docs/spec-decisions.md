# Decisions the owner settles in one step: Design

## Why

The owner is the slowest step in an agentic run, and most of what waits on them is a choice. Today
an agent records one as a free-text question (`tp ask`) and, when it cannot go on without an
answer, blocks the task (`tp block --needs-decision`). The skill asks for options, what each costs
and a recommendation, but only in prose: nothing can read them, so the owner reads paragraphs and
types an answer, and cannot say "do what you recommend" or "you choose" in one step.

A **decision** is a question with structure: a little context, two or three options each with a
one-line cost, the agent's recommendation, and whether the work waits. The owner settles one by
picking an option, taking the recommendation, or handing it to the agent, from the CLI, a TUI tab,
or a multiple-choice prompt in a Claude Code session.

## Decided with the owner (2026-12-07)

| Question | Decision |
|---|---|
| A new record, or questions grown? | Grow the question. A question with options is a decision; one without stays free text. |
| What does an agent's work do by default? | **Provisional**: the agent goes ahead with its recommendation; `--blocking` holds the task. |
| Hand-offs? | Both: **as recommended** settles it now; **agent decides** leaves it to the agent, which must record its choice and why. |
| Attached to? | Any task or milestone (any item), never the project alone. |
| An override of work already done? | `tp` adds a rework task under the same milestone. |
| Commands? | `tp ask` gains the structure; `tp decide` settles; `tp decisions` is the feed; `tp answer` stays for free text and custom answers. |
| Served in chat when? | Whenever the owner asks; unprompted only when a blocking decision holds work. |
| In `tp ui`? | A new Decisions tab across projects; blocking decisions also stay in Mine. |

## Approaches

- **A separate `decisions` list beside `questions`**: rejected. Two near-identical records, two sets
  of commands, and agents choosing between them inconsistently.
- **A decision as its own item kind (`Q-0001`)**: rejected. It would need ids, statuses, its own
  place in the tree and progress, for something that always belongs to an item.
- **Grow `Question`** (chosen): optional fields on the record that exists. Old questions stay valid;
  every view that lists open questions keeps working.

## Design

### The record

`Question` gains optional fields (its `extra="allow"` already lets an older `tp` read them):

- `context: str | None`: two or three lines the owner needs to choose.
- `options: list[Option]`: 2 to 3, each `Option(key, label, cost)`. Keys are `a`, `b`, `c` in
  order. Three, not four, so a multiple-choice prompt (at most four choices) always has room for
  "let the agent decide".
- `recommended: str | None`: an option key. Required for a provisional decision, which acts on it;
  optional for a blocking one, when the agent truly has no preference.
- `mode: provisional | blocking | None`: None for a free-text question.
- `delegated: Delegated | None`: `ts`, `by`, set when the owner hands the decision to the agent.
- `resolution: Resolution | None`: `choice` (an option key, or None for a custom answer), `note`,
  `via` (`owner`, `recommended`, `agent`, `custom`), `by`, `ts`.

A decision is a question with options. Settling one also fills `answer`, `answered_at` and
`answered_by` (`answer` reads `b: Yours first`, or the custom text), so every reader of today's
questions, and an older `tp`, sees it answered. A delegated decision stays unanswered until the
agent settles it.

**States**, read from the record (`decisions.state_of`):

- `waiting`: open, not delegated. It waits on the owner.
- `delegated`: open, handed to the agent.
- `settled`: answered.

**Store feature**: `decisions` (0.9.0, data), registered while any question has options. An older
`tp` must not write to such a store: it would let a task close past a delegated decision.

### Recording: `tp ask`

```bash
tp ask T-0062 "Rank 'waits on you' above 'stuck'?" \
  --context "Red should mean broken; the counts stay visible either way" \
  --option "Stuck first: already built" \
  --option "Yours first: re-order and its tests" \
  --recommend a [--blocking]
```

- `--option "label: cost"`, 2 to 3 times; the text after the first `:` is the cost. One option, or
  four, is `E_USAGE`. `--recommend`, `--context` and `--blocking` without options are `E_USAGE`.
- `--recommend` names a key; required unless `--blocking`.
- Provisional (the default): the status is left alone, as today.
- `--blocking`: the decision is recorded and the task is blocked with `needs_decision`, in one
  write, as `tp block --needs-decision` does (an open, unparked task; otherwise the transition's
  own refusal). A closed item takes only a provisional decision.
- A bulk file takes none of this; decisions are recorded on items that exist.

### Settling: `tp decide`, `tp answer`

```bash
tp decide T-0062 1 b [--note TEXT]     # the owner picks b
tp decide T-0062 1 --recommended        # as recommended
tp decide T-0062 1 --agent              # hand it to the agent
tp answer T-0062 1 "neither: ..."       # a custom answer
```

- Exactly one of a key, `--recommended`, `--agent`. `--recommended` with no recommendation, an
  unknown key, or `tp decide` on a question with no options is `E_USAGE`; no such question is
  `E_NOT_FOUND`.
- **The owner picks** (a key, `--recommended`, or `tp answer`): settled, `via` `owner`,
  `recommended` or `custom`.
- **`--agent`**: `delegated` is set; the decision stays open. The agent later runs
  `tp decide ID N KEY --note "why"`, which settles it with `via` `agent`; on a delegated decision
  the note is required (`E_USAGE` without one), as the owner asked to see the choice and the reason.
- **Unblocking**: when a decision is settled or delegated and the item is blocked with
  `needs_decision` and no other decision on it still waits on the owner, the item goes back to
  `todo` in the same write (`unblocked` in the JSON). Free-text questions keep today's rule: the
  owner answers and someone runs `tp unblock`.
- **Closing past a delegated decision**: `tp done` refuses an item with a delegated, unsettled
  decision (`E_OPEN_DECISION`, hint `tp decide ID N KEY --note "why"`); the agent records its
  choice before the work closes.
- **Re-deciding**: a later `tp decide` or `tp answer` replaces the resolution, as `tp answer` does.

**Rework on override.** The choice *in force* is the current resolution's, or, for an unsettled
provisional decision, the recommendation. When a decision on a **done** item is settled with a
different choice (a custom answer always differs), `tp` adds, in the same write, an agent task:

- titled `Rework T-X for decision N: <label or answer>`;
- under the item's milestone when it is open (never the Parked milestone); otherwise in the Inbox.
  The item is done, so it is never itself an open milestone;
- with the item's `verify`, and a description quoting the question, the choice in force, the new
  choice and its note;
- listed as `rework` in the JSON.

On an open item nothing is added: a note records the change, and the agent adjusts the work. On a
cancelled item, nothing.

### Reading: `tp decisions`, and everything else

- `tp decisions [--all] [--all-projects [--group G]]`: the feed. By default, the decisions waiting
  on the owner, blocking first, then by what the item frees (as `tp mine`), then priority and id.
  `--all` adds delegated and settled ones. Each entry: item id and title, `n`, the question,
  context, options with cost, the recommendation, mode, state, the item's status, and for a done
  item the commit it closed with (what an override would rework). The JSON is the contract an
  agent builds a multiple-choice prompt from.
- `tp show`: a decision prints its options, marking the recommended one and the choice.
- `tp questions`: decisions are listed too, with their state. `tp questions --open` keeps its
  meaning: no answer yet; delegated ones are marked.
- `tp status`: `decisions: N waiting (M blocking)` when N > 0; `decisions_waiting` in the JSON.
- `tp mine`: blocking decisions already appear (the item is `needs_decision`); provisional ones add
  one line, `N decisions waiting: tp decisions`.
- The session brief: a `### Decisions` line with the count and the blocking ones named, when any
  wait.

### `tp ui`: the Decisions tab

A tab across every project in the registry, one card per decision waiting on the owner, ordered as
`tp decisions`: the project and item, the question, the context, each option with its cost (the
recommended one marked), the mode, and what settling it unblocks. It is tab `5`. `n` on a decision,
here or on any tab, offers a picker: each option, `As recommended`, `Let the agent decide`, and a
custom answer, which then asks for its text. `Enter` opens the item's project. Settling reloads the
tab. Blocking decisions also stay in Mine, as the items they block do today.

Single keys were planned (`1`–`3` for options, `r`, `g`), but every one is taken: the digits switch
tabs, `r` reloads and `g` opens the go menu. The picker also works from Mine.

### Chat: serving decisions as multiple choice

The skill teaches it, for any agent with a multiple-choice prompt:

- **When**: whenever the owner asks for their decisions; unprompted only when a blocking decision
  holds work, at session start or when `tp next` has nothing ready.
- **How**: `tp decisions --json`, then up to four decisions per prompt. Each question carries the
  context; the options in key order with the recommended one first and labelled
  `(Recommended)`, each with its cost as the description; and a last option, "Let the agent
  decide". The prompt's own free-text choice is a custom answer.
- **Recording**: a picked option is `tp decide ID N KEY`; "Let the agent decide" is
  `tp decide ID N --agent`; free text is `tp answer ID N "..."`. Then report what each settled,
  unblocked or created as rework.
- **Writing decisions**: one choice per decision; the cost names what changes and what it takes;
  never two options that differ only in wording; recommend unless genuinely unsure, and then block.

An agent records only what the owner chose, in that session; it settles on its own only a decision
delegated to it, with a note. `tp` records the actor of every resolution, but cannot tell a person
from an agent at the command line, so this is the skill's rule, as for `tp answer` today.

## Left to the builder

Module layout (a `decisions.py` for the record's rules beside `questions.py`); exact wording;
the TUI card layout within the existing tab framework; tests following the existing suites.
