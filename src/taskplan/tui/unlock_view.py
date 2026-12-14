"""What the Unlock screen shows for one target, with no Textual.

`unlock_view` walks the target (`unlock.build_unlock`) across `walk_sources`: the snapshot's
projects (`snapshot_stores`, and why each closed one cannot be read), then every other registered
project, since `tp ui --group` narrows the rows shown, never a wait. Those it opens through the
snapshot's `OutsideProjects`, and it resolves waits with the snapshot's `WaitReader`, so walking
again on the screen's return reads neither git nor a store a second time in one load. It lays the walk out as the title (the target's id and title, then
`unlock_rows.unlock_summary` on a line of its own, so a long title never pushes it off screen)
and the rows, with the row each sits under (`unlock_rows.unlock_layout`). A target that cannot be
walked now, because its project closed on the last reload or the task is gone, gets no rows and
its error as `problem`.

A row's key is a qualified id, `#n` after the first of a repeated one; `task_key` strips the
suffix so the app finds the row's task through the snapshot. `unlock_refusal` says why a row names
no task here (its project unreadable, or the id not in its project's store), and `unlock_detail`
is the panel's text for such a row: that refusal, then `tp plan unlock TARGET`. A row whose task is
loaded shows the task itself (`detail_view.task_view`, through the Unlock screen).
"""

import dataclasses
from collections.abc import Collection

from loguru import logger

from ..errors import TpError
from ..models import Task
from ..projects import split_qualified
from ..registry import Registry
from ..unlock import build_unlock
from ..unlock_sources import UnlockSources, add_project
from .data import Snapshot
from .rows import Row, error_text
from .unlock_rows import unlock_layout, unlock_summary, unlock_yours

_REPEAT = "#"


@dataclasses.dataclass(frozen=True)
class UnlockView:
    """One target's chain as the Unlock screen shows it; `problem` is set when it cannot be walked.

    `outside` names the projects the walk read beyond the snapshot, which `--group` left out;
    `yours` flags each row whose Who is "you", for `]` and `[`; `parents` maps each row but the
    target's to the row it sits under, for the find bar.
    """

    target: str
    title: str
    rows: list[Row]
    problem: str | None = None
    outside: frozenset[str] = frozenset()
    yours: list[bool] = dataclasses.field(default_factory=list)
    parents: dict[str, str] = dataclasses.field(default_factory=dict)


def snapshot_stores(snapshot: Snapshot) -> dict[str, dict[str, Task]]:
    """Return each readable project's working tasks, as `build_unlock` reads them.

    Args:
        snapshot: The loaded projects.

    Returns:
        Each readable project's tasks, by project name, then by id.
    """
    return {name: project.tasks for name, project in snapshot.projects.items()}


def walk_sources(snapshot: Snapshot, registry: Registry) -> UnlockSources:
    """Return what the walk reads: the snapshot's projects, then every registered one outside it.

    Args:
        snapshot: The loaded projects, perhaps narrowed by `--group`; it keeps those beyond it
            once opened.
        registry: The project registry, whose other projects a wait may lead into.

    Returns:
        Each readable project's tasks, and why each unreadable one could not be read.
    """
    sources = UnlockSources(snapshot_stores(snapshot))
    for closed in snapshot.closed:
        add_project(sources, closed)
    for name in sorted(registry.projects):
        if sources.has(name):
            continue
        found = snapshot.outside.open(registry, name)
        if found is not None:
            add_project(sources, found)
    return sources


def unlock_view(snapshot: Snapshot, target: str, registry: Registry) -> UnlockView:
    """Return the title line and rows of the chain beneath `target`, or why it cannot be walked.

    Args:
        snapshot: The loaded projects, whose reader resolves `waits_on` entries against each
            project's `main_ref`.
        target: The qualified id to walk from, such as `api:M-0001`.
        registry: The project registry, for the projects the snapshot leaves out.

    Returns:
        The target's view; one with no rows and a `problem` when it cannot be walked.
    """
    sources = walk_sources(snapshot, registry)
    try:
        tree = build_unlock(target, sources.stores, snapshot.reader, unreadable=sources.unreadable)
    except TpError as error:
        logger.exception("cannot walk what unlocks {}: {}", target, error)
        problem = f"{target} cannot be read\n\n{error_text(error)}\n\nr reloads"
        return UnlockView(target, f"Unlock {target}  cannot be read", [], problem)
    root = tree.root
    title = f"Unlock {root.id} {root.title}\n{unlock_summary(tree)}"
    outside = frozenset(sources.stores) - frozenset(snapshot.projects)
    laid = unlock_layout(tree)
    yours = unlock_yours(tree)
    return UnlockView(target, title, laid.rows, outside=outside, yours=yours, parents=laid.parents)


def task_key(key: str | None) -> str | None:
    """Return the qualified id an Unlock row key names, its `#n` repeat suffix stripped.

    Args:
        key: An Unlock row key, or None for an empty table.

    Returns:
        The qualified id, or None.
    """
    if key is None:
        return None
    return key.partition(_REPEAT)[0]


def _outside_reason(snapshot: Snapshot, qualified_id: str) -> str:
    """Return why a row in a project the walk read beyond the snapshot cannot be acted on."""
    if not snapshot.groups:
        return f"{qualified_id} is not loaded; r reloads"
    groups = ", ".join(sorted(snapshot.groups))
    return f"{qualified_id} is outside --group {groups}; tp ui without --group acts on it"


def unlock_refusal(
    snapshot: Snapshot, key: str | None, outside: Collection[str] = ()
) -> str | None:
    """Return why the Unlock row `key` names no task here, or None when it names one.

    Args:
        snapshot: The loaded projects.
        key: The row key under the cursor, with or without its `#n` suffix; None for no row.
        outside: The projects the walk read beyond the snapshot, which `--group` left out.

    Returns:
        That the row's project is outside the snapshot or cannot be read here, or that its id is
        not in its project's store; None for a row whose task is loaded.
    """
    qualified_id = task_key(key)
    if qualified_id is None:
        return "nothing to act on here"
    qualified = split_qualified(qualified_id)
    if qualified.project in outside:
        return _outside_reason(snapshot, qualified_id)
    project = snapshot.projects.get(qualified.project or "")
    if project is None:
        return f"{qualified_id} cannot be read here"
    if qualified.id not in project.tasks:
        return f"{qualified_id} is not in its project's store"
    return None


def unlock_detail(snapshot: Snapshot, view: UnlockView, key: str | None) -> str:
    """Return the detail panel's text for the Unlock row `key`, which names no task loaded here.

    Args:
        snapshot: The loaded projects.
        view: The chain shown, for its target and any problem.
        key: The row key under the cursor, or None for an empty table.

    Returns:
        Why the chain cannot be walked; else why the row names no task, then the command that
        prints the same chain.
    """
    if view.problem:
        return view.problem
    chain = f"The chain: $ tp plan unlock {view.target}"
    reason = unlock_refusal(snapshot, key, view.outside)
    return chain if reason is None else f"{reason}\n\n{chain}"
