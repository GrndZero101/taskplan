"""Launching from `tp ui`: a terminal, a link or claude on the selected task.

The flow: `TpApp.action_launch` hands the selected task to `launch`, which asks which link when
the task's description holds several (a `widgets.Choice`, whose pick comes back to
`launch_link`); a terminal asks where to open first when the runbook names folders that exist here
(`_launch_terminal`, `launching.runbook_dirs`). `launch_link` plans the launch through the task's project's runtime
(`actions.plan_open`), and `_start` starts it: a link with no browser here is copied instead; an
inline launch runs with the app suspended (`_run_launch`), and every project is read again when
it returns; any other runs detached. Both go through the app's injected `starter`.
"""

from functools import partial
from pathlib import Path

from textual.app import SuspendNotSupported

from .. import actions
from ..errors import TpError
from ..launching import Launch, LaunchError, Target, runbook_dirs, task_links
from . import selection
from .detail_view import NO_LINKS, command_line
from .nav_app import NavApp
from .rows import error_text
from .selection import Selected
from .widgets import Choice


def launch(app: NavApp, current: Selected, target: Target) -> None:
    """Launch `target` on the selected task; pick the link first when it has several.

    Args:
        app: The app, to ask, say and start with.
        current: The task under the cursor.
        target: What to open the task in: a terminal, a link or claude.
    """
    links = task_links(current.task.description or "")
    if target is Target.browser and not links:
        app.say(NO_LINKS, "warning")
        return
    if target is Target.browser and len(links) > 1:
        pick = Choice("Which link?", links)
        app.push_screen(pick, partial(launch_link, app, current, target))
        return
    if target is Target.terminal:
        _launch_terminal(app, current)
        return
    launch_link(app, current, target, 0)


def _launch_terminal(app: NavApp, current: Selected) -> None:
    """Open the shell at the project root, or ask where when the runbook names other folders."""
    project = app.snapshot.projects.get(current.project)
    root = project.root if project is not None else None
    named = runbook_dirs(current.task.description or "")
    dirs = [path for path in named if path != root]
    if not dirs:
        launch_link(app, current, Target.terminal, 0)
        return
    places = [f"{root} (the project root)", *(str(path) for path in dirs)]
    pick = Choice("Open the shell where?", places)
    app.push_screen(pick, partial(_terminal_in, app, current, dirs))


def _terminal_in(app: NavApp, current: Selected, dirs: list[Path], index: int | None) -> None:
    """Open the shell where the owner picked: 0 is the root, then each folder in `dirs`."""
    if index is None:
        return
    directory = dirs[index - 1] if index > 0 else None
    launch_link(app, current, Target.terminal, 0, directory=directory)


def launch_link(
    app: NavApp,
    current: Selected,
    target: Target,
    index: int | None,
    *,
    directory: Path | None = None,
) -> None:
    """Plan the launch, with link `index`, and start it; a cancelled pick starts nothing.

    Args:
        app: The app, to say and start with.
        current: The task under the cursor.
        target: What to open the task in.
        index: The link picked, from 0; None when the pick was cancelled.
        directory: Where a terminal starts, when not the project root.
    """
    if index is None:
        return
    request = selection.open_(current, target, link=index + 1, directory=directory)
    try:
        rt = app.runtime_for(current.project)
        planned = actions.plan_open(rt, request, app.environ)
        root = actions.open_directory(rt, request)
    except TpError as error:
        app.log(f"{command_line(request)} refused: {error}")
        app.say(error_text(error), "error")
        return
    _start(app, planned, root, request)


def _start(app: NavApp, launch: Launch, root: Path, request: actions.Open) -> None:
    """Start `launch`: show a link there is no browser for, run inline suspended, or detach."""
    if not launch.argv and not launch.use_webbrowser:
        url = launch.url or ""
        app.copy_to_clipboard(url)
        app.say(f"{url} (copied: no browser here)")
        return
    try:
        pane = _run_launch(app, launch, root)
    except LaunchError as error:
        app.log(f"{command_line(request)} failed: {error!r}")
        app.say(error_text(error), "error")
        return
    except SuspendNotSupported as error:
        app.log(f"cannot suspend: {error!r}")
        hint = "run it inside tmux, or set a terminal in the registry's [launch] table"
        app.say(f"cannot run {command_line(request)} inline here; {hint}", "error")
        return
    if pane is not None:
        app.shell_panes[request.project or ""] = pane
        app.say(f"opened a shell beside tp ui, tmux pane {pane}")
        return
    app.say(f"started {command_line(request)}")


def _run_launch(app: NavApp, launch: Launch, root: Path) -> str | None:
    """Run `launch`: detached as it is, or inline with the app suspended.

    Returns:
        The tmux pane a split opened, else None.
    """
    if not launch.inline:
        return app.starter(launch, root)
    with app.suspend():
        app.starter(launch, root)
    app.reload_all()  # what ran in this terminal, claude above all, may have changed the plan
    return None
