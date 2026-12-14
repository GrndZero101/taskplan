"""`tp plan unlock`: what stands between a task or milestone and done, across projects."""

import sys

import typer

from ..options import Runtime, runtime
from ..projects import project_name_for
from ..registry import load_registry, registry_path
from ..render.progress import glyphs_for
from ..render.unlock import unlock_view
from ..unlock import build_unlock, unlock_data
from ..unlock_sources import UnlockSources, registry_sources
from ..waits import WaitReader
from .args import TaskIdArg


def unlock_stores(rt: Runtime) -> tuple[str, UnlockSources]:
    """Return this store's project name, and the walk's sources: every registered project.

    Args:
        rt: The runtime of this invocation.

    Returns:
        The current store's registered name (its directory name when unregistered), and each
        readable project's tasks by name then id, with why each unreadable one was not read. The
        current store is always included.
    """
    registry = load_registry(registry_path())
    root = rt.root()
    name = project_name_for(root, registry) or root.name
    sources = registry_sources(registry)
    sources.stores.setdefault(name, {task.id: task for task in rt.store().load_tasks()})
    return name, sources


def unlock_command(ctx: typer.Context, task_id: TaskIdArg) -> None:
    """Show what stands between a task or milestone and done, across projects."""
    rt = runtime(ctx)
    name, sources = unlock_stores(rt)
    # The id argument's callback strips `api:` and aims the runtime at api, so `name` is its project.
    target = f"{name}:{task_id}"
    tree = build_unlock(target, sources.stores, WaitReader(), unreadable=sources.unreadable)
    icons = glyphs_for(rt.settings.icons, sys.stdout.encoding)
    rt.emitter.ok(unlock_data(tree), unlock_view(tree, icons))
