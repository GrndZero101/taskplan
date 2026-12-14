# Planning: tasks, verify commands, criteria and refs

## Adding a task

`tp task add "Title" --verify "CMD" --accept "..." --parent M-0001 --dep T-0003` adds one task and
prints an acknowledgement with its id. When the project sets `require_parent`, `tp task add` needs
`--parent M-ID` (or `--inbox`); without one it refuses with `E_VALIDATION`, and
`details.milestones` lists the open milestones.

## Verify commands

- Fast and specific: `uv run pytest tests/test_auth.py -q`, not the whole suite.
- Deterministic: no network, no sleeps, no dependence on the order tests run in.
- Exit 0 must mean the acceptance criteria hold. A command that always passes is a lie.
- A milestone's verify runs the full gate, e.g. `uv run pytest -q && prek run --all-files`. A
  milestone is never started: once its children are closed, `tp task done M-ID` closes it from todo
  (`tp task done` of its last child names it as `next`).
- `tp task verify ID` on a done or cancelled task runs the command and writes nothing
  (`"recorded": false`), so checking closed work leaves the tree clean.

## Acceptance criteria

Each is one checkable statement: "`tp task next` exits 3 when no task is ready", not "next works".
Add them with `--accept` (repeatable) on `tp task add`, or `tp task edit ID --add-accept "..."`.
Reword one by removing it exactly as `tp task show ID` prints it and adding the new text in the same
edit: `tp task edit ID --rm-accept "old" --add-accept "new"`. The task keeps its id and history, and
`tp store log --task ID` keeps the old wording.

## Refs to the repository's docs

`refs` names the repository's own files a task implements, such as `docs/04-design.md#fifo`.
`tp task brief ID` prints the task with the section each ref names, its linked docs and done
dependencies, in one read, so you need not open whole documents (`--blind` for a verifier);
`tp task next --start --brief` prints the same as it claims the task. Add refs with `--ref` on
`tp task add` (repeatable), `refs:` in a bulk file, or `tp task edit ID --add-ref PATH#anchor`.
`tp store check` reports a ref whose file or heading is gone.

## Breaking a spec into tasks

Write the spec as a doc (`tp doc new "Auth spec" --kind spec --from-file spec.md`), then create
its tasks in one go from a YAML file. `key` gives a task a name that `parent` and `depends_on`
can refer to before ids exist:

```yaml
tasks:
  - key: auth
    title: Auth
    kind: milestone
    verify: uv run pytest -q
  - key: session
    title: Session model
    parent: auth
    verify: uv run pytest tests/test_session.py -q
    acceptance: ["sessions expire after 24h"]
    docs: [D-0001]
    refs: [docs/auth.md#sessions]
  - title: OAuth callback
    parent: auth
    depends_on: [session]
    verify: uv run pytest tests/test_oauth.py -q
```

`meta` is a mapping (`meta: {owner: alice}`) or, as `--meta` takes it, a list of `key=value`
strings (`meta: [owner=alice]`). `tp task add --from-file tasks.yaml` prints `created`, an
acknowledgement per new task, and `keys`, the id each key became; nothing is created if any item
is invalid.

## Splitting or replacing work

When work moves to other tasks, cancel the old one with each new one named:
`tp task cancel T-0016 --reason "split" --replaced-by T-0051 --replaced-by T-0052`. Every open task
that depended on it then depends on the replacements instead (`moved_dependents`), with a note
saying why. A plain `tp task cancel` lists the open tasks still depending on it (`dependents`) and
warns `cancelled-dependency` for each: decide then whether each one is still needed, and fix it with
the `tp task edit` the warning names, or cancel it too. A cancelled dependency blocks
`tp task start` until it is fixed; `tp store check` warns about every one left.
