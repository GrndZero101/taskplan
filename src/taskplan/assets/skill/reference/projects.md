# Other projects, and waits

When the host has a project registry (`tp projects list`), other repositories' plans are in
reach by name. Use them only when the task is about that project's work.

- Read: `tp --project api status`, `tp task show api:T-0012`. Over all projects:
  `tp status --all-projects`, `tp task list --all-projects --ready`.
- Write: `tp task note api:T-0012 "..."`, `tp --project api add "..." --verify "..."`. The other
  project's own rules apply, your `TP_*` variables do not, and its verify runs in its root. The
  change is left **uncommitted** in that repository; tell the user, and never commit there
  yourself. A write is refused while that repository is mid-merge or rebase.
- Wait: `tp task add "..." --wait api:T-0012` holds the task until `api:T-0012` is done and
  committed on that project's main. A held task is never ready, and `tp task start` refuses it. Work
  on something else, or ask in the other project.
- `--wait` refuses this store's own project (use `--dep`) and, from a public store, any private
  project: `E_VISIBILITY` means the link must not be committed here at all.
