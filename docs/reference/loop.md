# The loop

How an agent works through a plan, one task at a time.

`tp` is a persistent task and plan store for Claude Code's long unattended runs, and for the people
reviewing them. State lives in `.plan/` and is committed with the code, so it survives context
compaction, `/clear` and fresh sessions. Every task can carry a verify command, and `tp done`
refuses to close a task until that command exits 0.

```bash
tp init                                   # create .plan/, and in git the merge driver; idempotent
tp add "Auth" --kind milestone --verify "uv run pytest -q"
tp add "Session model" --parent M-0001 --verify "uv run pytest tests/test_session.py -q" \
    --accept "sessions expire after 24h"
tp next --start --brief                   # claim the next ready task and print its brief;
                                          # exit 3 if none is ready
tp note T-0001 "chose opaque ids"
tp verify T-0001                          # run its verify command; exit 2 if it fails
git commit -am "feat: sessions" -m "$(tp --no-json trailer T-0001)"
tp done T-0001 --fold-plan                # verify again, close, and amend .plan/ into that
                                          # commit; names the next task, or what waits instead
tp export plan -o PLAN.md                 # regenerate the human-readable plan
```

That is the loop an agent runs, one task at a time: `tp next --start --brief`, work,
`tp verify ID` until it passes, commit with the task's trailer, `tp done ID --fold-plan`, then on
to the task `tp done` names in `next`. `tp next` alone only shows the task, and `tp start ID`
claims a task you name. `--fold-plan` needs an unpushed work commit carrying the trailer; once the
commit is pushed, `tp done ID --commit-head --commit-plan` records it and commits `.plan/` on its
own (see [Branches, plan commits and preflight](git.md#branches-plan-commits-and-preflight)).
