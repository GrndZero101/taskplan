"""Which screen each `tp ui` tab is, and making a tab show a step's subject.

`TAB_SCREENS` maps each tab, in order, to the factory its mode builds its screen with, on the
tab's first visit (`NavApp.on_mount`); each factory takes the app as the `SnapshotHolder` the
screen reads. `fill_tab` makes a tab show a step's subject: a project on tab 3
(`ProjectScreen.show_project`), a target on tab 4 (`UnlockScreen.retarget`), and a cursor to land
on.
"""

from collections.abc import Callable

from .decisions_screen import DecisionsScreen
from .history import Step
from .holder import SnapshotHolder
from .keys import Tab
from .list_screen import ListScreen
from .mine_screen import MineScreen
from .project_screen import ProjectScreen
from .projects_screen import ProjectsScreen
from .unlock_screen import UnlockScreen


def fill_tab(screen: ListScreen, step: Step, cursor: str | None) -> None:
    """Make `screen` show `step`'s subject, and put its cursor on row `cursor` if given.

    Args:
        screen: The step's tab.
        step: The tab and the project or target it is to show.
        cursor: A row key to land on, or None to keep the cursor where it was.
    """
    if isinstance(screen, ProjectScreen):
        screen.show_project(step.subject, cursor)
        return
    if isinstance(screen, UnlockScreen):
        screen.retarget(step.subject)
    if cursor is not None:
        screen.aim_at(cursor)


def projects_tab(app: SnapshotHolder) -> ListScreen:
    """Build tab 1, the projects.

    Args:
        app: The app the tab reads its rows from.

    Returns:
        The Projects screen.
    """
    return ProjectsScreen(app)


def mine_tab(app: SnapshotHolder) -> ListScreen:
    """Build tab 2, what waits on the owner.

    Args:
        app: The app the tab reads its rows from.

    Returns:
        The Mine screen.
    """
    return MineScreen(app)


def project_tab(app: SnapshotHolder) -> ListScreen:
    """Build tab 3, one project, empty until `go` fills it.

    Args:
        app: The app the tab reads its rows from.

    Returns:
        The Project screen.
    """
    return ProjectScreen(app)


def unlock_tab(app: SnapshotHolder) -> ListScreen:
    """Build tab 4, one target's chain, empty until `go` fills it.

    Args:
        app: The app the tab reads its rows from.

    Returns:
        The Unlock screen.
    """
    return UnlockScreen(app)


def decisions_tab(app: SnapshotHolder) -> ListScreen:
    """Build tab 5, the decisions waiting on the owner.

    Args:
        app: The app the tab reads its rows from.

    Returns:
        The Decisions screen.
    """
    return DecisionsScreen(app)


# Each tab, in order, and the factory its mode builds its screen with.
TAB_SCREENS: dict[Tab, Callable[[SnapshotHolder], ListScreen]] = {
    Tab.projects: projects_tab,
    Tab.mine: mine_tab,
    Tab.project: project_tab,
    Tab.unlock: unlock_tab,
    Tab.decisions: decisions_tab,
}
