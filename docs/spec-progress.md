# Progress at a glance

## Why

The owner runs many projects and most never seem to finish: work found while doing work is added
as fast as work closes. There is no quick answer to "where does each project stand?" `tp tree`
draws a bar per milestone of one project; `tp status --all-projects` counts statuses but shows no
progress, and its table wraps in a normal terminal. A person wants one glance; an agent wants the
same numbers in JSON.

## Two figures

**Overall:** done out of all the work, so a growing backlog shows as a falling or stuck figure.
**Focus:** done out of the work under focused milestones (`tp focus`), the finish line the owner
chose, so progress toward it shows even while the backlog grows. Both, side by side; the focus
figure is absent when nothing is focused.

## Counting

- Work is every task except milestones, which only hold other tasks, cancelled tasks and parked
  tasks (docs/spec-parked.md). Checkpoints count: they are work, the owner's.
- `done` is the work done; `total` the work counted; `left` is `total - done`, blocked included.
- `percent` is `floor(100 * done / total)`, so nothing reads 100 until it is finished; it is
  `null` (shown `-`) when `total` is 0.
- Focus counts the work whose `parent` is a focused milestone, by the same rules; several focused
  milestones count together. `milestones` lists their ids.
- Milestones are counted, not given a percent: done out of those not cancelled, the Parked
  milestone aside. They vary too much in size for a percent of them to mean much, but finished
  milestones only go up while the work's percent can fall as work is found, so the count shows the
  chunks finished.
- Checkpoints are counted apart as well, done out of those counted as work: the work less the
  checkpoints is the summary strip's Tasks, so the two add up to the work the percent counts.
- Behind the owner is the open work that waits, directly or through others, on an open item of the
  owner's: a checkpoint or a `--owner human` task, parked ones aside. It walks the edges `tp mine`
  ranks by (`frees.frees_counts`: dependents, and through a milestone to what waits on it), counts
  each task once, and leaves out milestones and the owner's own items. Only this store's tasks
  count: a task in another project waiting through `waits_on` is not followed.

One pure function, `progress.project_progress(tasks)`, computes both from `{id: Task}`. Every view
calls it, so none can disagree.

## JSON

A `progress` object: `{done, total, left, cancelled, percent, milestones, focus, parked,
checkpoints, behind_owner}`, where `milestones` and `checkpoints` are `{done, total}` and `focus`
is `{milestones, done, total, left, percent}` or `null`. `parked` counts the parked tasks, which
are in no other figure; `behind_owner` is the count of open work behind the owner.

- `tp status`: `data.progress`.
- `tp status --all-projects`: `progress` in each available project's `status`, and `data.totals`,
  the work, the milestones, the checkpoints and `behind_owner` summed over every available
  project (focus is not summed: `totals.focus` is absent).
- `tp tree`: `data.progress`.

## Screens

`tp status` gains a first line:

```text
◔ 14% done · 10 of 74 · 64 left · 1 of 10 milestones · focus ◕ 75% (6 of 8, M-0008)
```

`tp status --all-projects` becomes one compact row per project, then a total row:

```text
Project        Group   Done          Left   Milestones Focus Ready Doing Blocked Waiting
hosting        infra   ██████░░  76%    9            -     -     1     4       0       0
platform       infra   █░░░░░░░  15%   54  0/10 ○   0% ◕  75%    25     0       6       2
...
all projects           ███░░░░░  38%  178  7/49 ◔  14%
```

The per-status counts column goes (it is what wrapped); the counts stay in the JSON. Every row stays
one line: a narrow terminal cuts Group short first, never a project's name. A project with no
`.plan/` is listed on one `without a plan:` line; one that cannot be read is a dim row marked
`unreadable`, its error below the table. When the terminal is wide enough for it, each Milestones
cell adds its percent, `3/7 ◑  42%`; when not, it is the count alone. Rows go by name, or with
`--sort done` or `--sort milestones` by that percent, lowest first or with `--desc` highest first;
ties go by name, and a project with no figure to sort on goes last either way. Each part of a cell
is padded to the widest in its column, so fractions, pies and percents line up down the table.

A dim line under the table splits the work and says what is the owner's:

```text
Tasks 342/590 (57%)   Checkpoints 15/27 (55%)   Yours 30 now · holding 17 of 260 left (6%)
```

`Yours N now` is what Mine lists to act on now; `holding` is `behind_owner` out of the work left.
The holding part goes when nothing waits on the owner, and the owner's part when nothing is
theirs. A count of nothing, `0/0`, has no percent.

The Projects tab of `tp ui` opens with the same figures as one strip, the milestones counted too:

```text
Overall  █████░░░ 57%   Milestones 37/97 (38%)   Tasks 342/590 (57%)   Checkpoints 15/27 (55%)   Yours 30 now · holding 17 of 260 left (6%)
```

It totals the projects the tab lists, and reads `Shown` in place of `Overall` when `v` shows
only yours or `tp ui` was opened on some groups. A project's detail pane carries its own
`Yours … holding …` line. Both screens word these parts with one function
(`render.summary.summary_parts`), so they cannot disagree.

`tp tree` gains the project's line above the milestones:

```text
platform  █░░░░░░░ 13% · 10 of 74 · 64 left · 1 of 10 milestones · focus 75%
```

The bar is the tree's existing eight-cell bar, with its ASCII form where the tree uses one.

`tp tree --all-projects` puts the two together: each project's tree line, then a line per open
milestone, its bar and `done/total` padded to line up across projects:

```text
platform  █░░░░░░░ ◔ 15% · 10 of 64 · 54 left · 0 of 10 milestones
  M-0001  ░░░░░░░░  0/2  Phases 1 and 3: storage locked down · blocked: 2
  M-0004  █░░░░░░░ 2/18  Phase 7: later · agent: 15 ready · 1 waiting
```

`--focus` narrows it to focused milestones, the finish lines across the estate.

### Colour and icons

Every percent, and every bar, takes a colour from one scale: red at 0, through amber at 50, to
green at 99, blended in between, so 30% and 40% differ and a project's colour moves as work
finishes. 100% is bold bright green; no work at all is dim. Rich lowers the colour to what the
terminal can show (256 or 16 colours), and drops it for a pipe or `NO_COLOR`, so the text alone
must carry the figure: the colour only repeats it.

A percent also has a pie that fills with it. Which glyphs depends on the terminal's font, which
`tp` cannot detect, so it is a run setting, `--icons` or `TP_ICONS`:

| `icons` | 0% | between | 100% |
|---|---|---|---|
| `unicode` (default) | `○` | `◔` `◑` `◕` | `●` |
| `nerd` (a Nerd Font) | circle outline | seven circle slices | check circle |
| `ascii` | none | none | none |

`ascii` also draws bars as `#` and `-`. A terminal whose encoding cannot hold the glyphs gets
`ascii` whatever the setting says.

## Not in scope

A history of progress over time, and weighting tasks by size.
