"""The `tp ui` app's frame: its tabs, moving between them and along their rows, and its notes.

`NavApp` is the base of `app.TpApp`, which adds acting on a task; it holds the snapshot and the
injected dependencies (`__init__`), and starts its history with the steps it is given
(`start.start_steps` picks them for `tp ui`). On mount it registers one Textual mode per tab
(`tab_screens.TAB_SCREENS`: Projects, Mine, one project, Unlock), each built on its first visit,
then shows the last start step, and the note saying why it is not the one asked for, if any. `go` is the one way a tab changes: it fills tab 3 or 4 with the step's
subject (`tab_screens.fill_tab`), switches to the tab's mode, and records the step in `history`.
`1`-`4` and `m` go to a tab as it was left (`action_show_tab`, `subject_of`); Enter on a row, which
each tab's table binds to `action_open_selected`, or a click on it (`row_selected`), goes through
`open_selected` to tab 3 on the project the screen's `project_at` names, with the cursor on the
row's task. Escape (`action_back`) goes back one step of the history, restoring the tab and its
subject, without recording it; on a tab whose rows the find bar narrows it clears the find first.
`v` opens the shown tab's show menu (`action_show_menu`), a two-key menu (`action_chord`, whose
pick `_chosen` runs); `]` and `[` move to the owner's next or previous row on the shown tab
(`action_next_yours`, `ListScreen.step_yours`); `/` opens the shown tab's find bar (`action_find`,
`ListScreen.open_find`); the cursor keys move the shown tab's focused table (`_table`, `_move_by`).

While a dialog is open, or the find bar has focus, `check_action` keeps every app key but quit off
it, so a digit types into it and Escape closes the dialog, or clears the bar without going back a
step. A key meant for other tabs, such as `,` off Projects, runs nothing and says which tabs it
works on: `run_action` asks `keys.tab_refusal` before any key's action runs.

The tab in front shows its rows and the highlighted row's detail; an action key reads the cursor's
row from its focused table (`_cursor_key` -> `task_key`) and finds its task (`selected`,
`detail.selected_at`). On a screen whose row is no task, the screen's `refusal` is shown instead
(`_acting_on`); `_take` shows the sentence a key gets back when it does not apply. `say` shows a
note and keeps it in `notes`. Every copy goes out through `copy_to_clipboard`: OSC 52 to the
terminal, then the injected `copier`, which `tp ui` builds from `clipboard.clipboard_command`.
"""

import os
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import NamedTuple

from textual import on
from textual.app import App
from textual.dom import DOMNode
from textual.screen import ModalScreen
from textual.widgets import DataTable

from .. import actions
from ..config import GlobalOptions
from ..launching import Launch
from ..launching import start as start_launch
from ..options import Runtime, runtime_from_options
from ..project_sync import ProjectSync, sync_projects
from ..registry import Registry
from ..registry_check import EntryState
from ..tmux import TmuxRunner, run_tmux
from ..waits import WaitReader
from .block_marker import BlockMarker
from .data import Snapshot, load_snapshot, reload_project
from .detail import selected_at
from .divider import Divider
from .history import History, Step
from .keymap import ChordMenu, HelpScreen
from .keys import CHORDS, MENUS, Tab, tab_refusal
from .list_screen import FindBar, ListScreen
from .plan_stamps import ProjectStamp, changed_projects, project_roots, take_stamps
from .runbook_markdown import CURRENT_CLASS, RunbookFence
from .selection import Selected
from .split import Split, dragged_to, narrowed, toggled_zoom, widened
from .tab_screens import TAB_SCREENS, fill_tab

# An action Textual has parsed already: its namespace, name and arguments. Textual's own alias for
# it is a string at run time, which an annotation cannot join with `|`.
type ParsedAction = tuple[str, str, tuple[object, ...]]

SCROLL_LINES = 3  # how far Shift+up and Shift+down move the detail
POLL_SECONDS = 2.0  # how often to look for plan files written elsewhere


class Note(NamedTuple):
    """A message the app showed, kept so a test or a later log can read it."""

    severity: str
    message: str


def project_runtime(project: str) -> Runtime:
    """Return the runtime for acting on registered project `project`, as `tp --project` does.

    Args:
        project: The registered project's name.

    Returns:
        The runtime aimed at that project.
    """
    return runtime_from_options(GlobalOptions(project=project))


NERD_FONT_VARIABLE = "TP_NERD_FONT"  # set to 1 when the font has Nerd Font glyphs


class NavApp(App[None]):
    """The tabs, the history between them, the cursor on their rows, and the notes shown."""

    def __init__(  # noqa: PLR0913 - keyword-only injected dependencies, each with its default
        self,
        snapshot: Snapshot,
        registry: Registry,
        *,
        start: Sequence[Step] = (Step(Tab.projects),),
        note: str | None = None,
        runtime_for: Callable[[str], Runtime] = project_runtime,
        environ: Mapping[str, str] = os.environ,
        starter: Callable[[Launch, Path], str | None] = start_launch,
        runner: Callable[[Runtime, actions.Request], object] = actions.run,
        poll_seconds: float = POLL_SECONDS,
        tmux: TmuxRunner = run_tmux,
        copier: Callable[[str], None] | None = None,
        syncer: Callable[[list[EntryState]], list[ProjectSync]] = sync_projects,
    ) -> None:
        """Show `snapshot` at `start`'s last step, the earlier ones behind it for Escape.

        Say `note` once shown. Act with `runner` through `runtime_for`; launch with `starter`.
        Every `poll_seconds` (never, when 0), read again each project whose plan files changed.
        Talk to the shell panes `t` opens through `tmux`. Copy with `copier` too, besides
        OSC 52, when it is given (`clipboard.system_copier`). `S` fetches with `syncer`.
        """
        super().__init__()
        self.snapshot = snapshot
        self.stamps: dict[str, ProjectStamp] = take_stamps(project_roots(snapshot))
        self.poll_seconds = poll_seconds
        self.split = Split()
        self.tmux = tmux
        self.block_marker = BlockMarker()  # the block `c j`, `c k` and `c c` go from
        self.copier = copier
        self.shell_panes: dict[str, str] = {}  # each project's tmux pane `t` opened, by name
        self.registry = registry
        self.runtime_for = runtime_for
        self.environ = environ
        self.starter = starter
        self.runner = runner
        self.syncer = syncer
        self.synced: dict[str, ProjectSync] = {}  # the last `S`'s rows, by project name
        self.syncing = False
        self.notes: list[Note] = []
        self.history = History(start[0])
        for step in start[1:]:
            self.history.push(step)
        self.seen: set[Tab] = set()
        self.start_note = note

    def marked_block(self, task: str) -> int:
        """Return the current block's number on `task`, for its code block bar; 0 for none.

        Args:
            task: The qualified id of the task a detail panel shows.

        Returns:
            The block's number, from 1, or 0.
        """
        return self.block_marker.on(task)

    @property
    def nerd_font(self) -> bool:
        """Whether `TP_NERD_FONT` says the font has Nerd Font glyphs, for rounded tab pills.

        Returns:
            True when `TP_NERD_FONT` is `1`.
        """
        return self.environ.get(NERD_FONT_VARIABLE, "") == "1"

    def sends_blocks(self) -> bool:
        """Return True inside tmux, where a code block's bar offers `▶ send`.

        Returns:
            Whether `s` can send a block to a shell pane here.
        """
        return "TMUX" in self.environ

    def move_marker(self, task: str, number: int) -> None:
        """Make block `number` of `task` the current block, highlight its bar and scroll to it.

        The pane scrolls only as far as it must: the whole block on screen when it fits, else
        its top. Every screen in the stack is redrawn, since a copy chosen from the menu can run
        before the menu has gone; the scroll waits for the next refresh, when it has.

        Args:
            task: The qualified id of the task.
            number: The block's number, from 1.
        """
        self.block_marker = BlockMarker(task, number)
        for screen in self.screen_stack:
            for fence in screen.query(RunbookFence):
                fence.refresh_header()
        self.call_after_refresh(self._scroll_to_current)

    def _scroll_to_current(self) -> None:
        """Scroll the shown tab's current block into view, once any menu over it has gone."""
        for fence in self.screen.query(RunbookFence):
            if fence.has_class(CURRENT_CLASS):
                fence.scroll_visible(animate=False)

    def copy_to_clipboard(self, text: str) -> None:
        """Copy `text` through the terminal's OSC 52, and through the system's clipboard command.

        A multiplexer can drop OSC 52, so every copy (a `y` chord, a block's number, a selection
        with ctrl+c) also goes to `copier` when the app was given one.

        Args:
            text: The text to copy.
        """
        super().copy_to_clipboard(text)
        if self.copier is not None:
            self.copier(text)

    def on_mount(self) -> None:
        """Register a mode per tab, each built on its first visit, show the start tab and its note."""
        for tab, build in TAB_SCREENS.items():
            self.add_mode(tab.value, partial(build, self))
        self.go(self.history.current, record=False)
        if self.start_note is not None:
            self.say(self.start_note, "warning")
        if self.poll_seconds > 0:
            self.set_interval(self.poll_seconds, self.poll_plans)

    def go(self, step: Step, *, record: bool = True, cursor: str | None = None) -> None:
        """Show `step`: fill tab 3 or 4 with its subject, switch to its tab, and record it.

        Args:
            step: The tab to show, and the project or target it shows.
            record: Whether to add the step to the history; Escape's own steps are not.
            cursor: A row key to put the cursor on in that tab, when it has that row.
        """
        if step.tab not in self.seen:
            self.switch_mode(step.tab.value)  # Textual builds the tab's screen on its first visit
            self.seen.add(step.tab)
        fill_tab(self._tab_screen(step.tab), step, cursor)
        self.switch_mode(step.tab.value)
        if record:
            self.history.push(step)

    def _tab_screen(self, tab: Tab) -> ListScreen:
        """Return the screen at the bottom of tab `tab`'s mode, beneath any dialog.

        Raises:
            TypeError: When the tab's mode was built with something other than a list screen.
        """
        base = self.get_screen_stack(tab.value)[0]
        if not isinstance(base, ListScreen):
            message = f"tab {tab} holds a {type(base).__name__}; register a ListScreen for it"
            raise TypeError(message)
        return base

    def subject_of(self, tab: Tab) -> str | None:
        """Return what tab `tab` shows now, for its key and the tab bar.

        Args:
            tab: The tab asked about.

        Returns:
            Tab 3's project or tab 4's target; None for the other tabs and for one not yet shown.
        """
        return self._tab_screen(tab).subject() if tab in self.seen else None

    def action_show_tab(self, tab: str) -> None:
        """Go to tab `tab`, showing what it showed when it was left.

        Args:
            tab: The tab's name.
        """
        chosen = Tab(tab)
        self.go(Step(chosen, self.subject_of(chosen)))

    async def action_back(self) -> None:
        """Clear the shown tab's find first; else go back one step, to the tab shown before.

        Textual's own `back` pops a screen; here a tab is a mode, and Escape walks the history. At
        the first step it does nothing. A tab whose rows the find bar narrows gets them all back
        instead, so Escape never leaves a narrowed tab behind.
        """
        shown = self._shown()
        if shown is not None and shown.find_text:
            shown.close_find()
            return
        step = self.history.back()
        if step is not None:
            self.go(step, record=False)

    def _shown(self) -> ListScreen | None:
        """Return the tab in front, under any dialog open over it."""
        for screen in reversed(self.screen_stack):
            if isinstance(screen, ListScreen):
                return screen
        return None

    def action_widen_detail(self) -> None:
        """Make the detail pane one step wider, on every tab."""
        shown = self._shown()
        if shown is not None:
            self._set_split(widened(self.split, shown.detail_share()))

    def action_narrow_detail(self) -> None:
        """Make the detail pane one step narrower, on every tab."""
        shown = self._shown()
        if shown is not None:
            self._set_split(narrowed(self.split, shown.detail_share()))

    def action_zoom_detail(self) -> None:
        """Show the detail pane across the whole body, or the list beside it again."""
        self._set_split(toggled_zoom(self.split))

    @on(Divider.Dragged)
    def divider_dragged(self, message: Divider.Dragged) -> None:
        """Move the split to where the divider is dragged, on every tab.

        Args:
            message: Where the pointer is on the screen.
        """
        shown = self._shown()
        if shown is None:
            return
        split = dragged_to(shown.share_at(message.x, message.y))
        if split != self.split:
            self._set_split(split)

    def _set_split(self, split: Split) -> None:
        """Keep `split` for the session and lay the tab in front out with it; others follow."""
        if split == self.split:
            self.say("the detail pane is as wide as it goes that way")
            return
        self.split = split
        shown = self._shown()
        if shown is not None:
            shown.lay_out()

    def reload_all(self) -> None:
        """Read every project again into the snapshot, and the tab in front with it."""
        stamps = take_stamps(project_roots(self.snapshot))  # before the read: a later write shows
        self.snapshot = load_snapshot(self.snapshot.groups, self.registry, WaitReader())
        self.stamps = stamps
        self._refresh()

    def reload_one(self, name: str) -> None:
        """Read project `name` again into the snapshot; the caller refreshes the screen.

        Args:
            name: The registered project's name.
        """
        roots = project_roots(self.snapshot)
        stamps = take_stamps({name: roots[name]}) if name in roots else {}
        self.snapshot = reload_project(self.snapshot, name, self.registry, WaitReader())
        self.stamps.update(stamps)

    def poll_plans(self) -> None:
        """Read again each project whose plan files changed since it was read, then the front tab.

        A project that was readable and cannot be read now, as while another `tp` writes it,
        keeps what was last read and its old stamp, so the next poll tries it again.
        """
        now = take_stamps(project_roots(self.snapshot))
        names = changed_projects(self.stamps, now)
        if not names:
            return
        for name in names:
            self._poll_one(name, now[name])
        self._refresh()

    def _poll_one(self, name: str, stamp: ProjectStamp) -> None:
        """Read project `name` again for a poll, keeping its last snapshot if it cannot be read."""
        was_open = name in self.snapshot.projects
        reread = reload_project(self.snapshot, name, self.registry, WaitReader())
        if was_open and name not in reread.projects:
            self.log(f"{name} cannot be read now; keeping what was read and trying again")
            return
        self.snapshot = reread
        self.stamps[name] = stamp

    def _refresh(self) -> None:
        """Re-read the snapshot into the list screen on top, if one is."""
        shown = self._shown()
        if shown is not None:
            shown.reload_rows()

    def action_mine(self) -> None:
        """Go to Mine, as `2` does."""
        self.go(Step(Tab.mine))

    @on(DataTable.RowHighlighted)
    def highlighted(self) -> None:
        """Show the highlighted row's detail."""
        self.show_detail()

    @on(DataTable.RowSelected)
    def row_selected(self) -> None:
        """Open the project of the row clicked; Enter runs `action_open_selected` instead."""
        self.open_selected()

    def open_selected(self) -> None:
        """Show the row's project in tab 3, on the row's task; or say why its row opens none."""
        shown = self._shown()
        if shown is None:
            return
        key = shown.cursor_key()
        project = shown.project_at(key)
        if project is not None:
            cursor = self._cursor_key() if self.selected() is not None else None
            self.go(Step(Tab.project, project), cursor=cursor)
            return
        reason = shown.refusal(key)
        if reason:
            self.say(reason, "warning")

    def say(self, message: str, severity: str = "information") -> None:
        """Show `message` as a notification and keep it in `notes`.

        Args:
            message: The text to show.
            severity: The Textual severity: `information`, `warning` or `error`.
        """
        self.notes.append(Note(severity, message))
        self.notify(message, severity=severity, markup=False)  # ty: ignore[invalid-argument-type]

    def log_line(self, message: str) -> None:
        """Keep a log line in the Textual log, never on the screen: the sink while the app runs.

        Args:
            message: The log line.
        """
        self.log(message.rstrip())

    def _cursor_key(self) -> str | None:
        """Return the task key of the row under the shown screen's cursor, or None with no row."""
        shown = self._shown()
        return shown.task_key() if shown is not None else None

    def selected(self) -> Selected | None:
        """Return the task under the cursor, or None when its row is no task loaded now.

        Returns:
            The cursor's task with its project, or None.
        """
        return selected_at(self.snapshot, self._cursor_key())

    def _acting_on(self) -> Selected | None:
        """Return the task under the cursor; with none, show the screen's reason if it has one."""
        current = self.selected()
        shown = self._shown()
        if current is None and shown is not None:
            reason = shown.refusal(self._cursor_key())
            if reason:
                self.say(reason, "warning")
        return current

    def show_detail(self) -> None:
        """Fill the detail pane for the row under the cursor."""
        shown = self._shown()
        if shown is not None:
            shown.show_detail()

    def _take[R](self, built: R | str) -> R | None:
        """Return the request built, or show why the key does not apply and return None."""
        if isinstance(built, str):
            self.say(built, "warning")
            return None
        return built

    def _keys_held(self) -> bool:
        """Return whether a dialog or the find bar has the keys, so the app's must stay off."""
        return isinstance(self.screen, ModalScreen) or isinstance(self.focused, FindBar)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Keep the app's keys off a dialog or the find bar, where their own keys work.

        Under a dialog a digit types and Escape closes it. In the find bar a letter or a digit
        types, and Escape is the bar's own: it clears the bar, never going back a step.

        Args:
            action: The action a key would run.
            parameters: Its arguments.

        Returns:
            False for any action but quit under a dialog or in the find bar; else the default.
        """
        if self._keys_held() and action != "quit":
            return False
        return super().check_action(action, parameters)

    async def run_action(
        self,
        action: str | ParsedAction,
        default_namespace: DOMNode | None = None,
        namespaces: Mapping[str, DOMNode] | None = None,
    ) -> bool:
        """Run `action`, unless it is a key's meant for other tabs: then say which tabs it works on.

        Args:
            action: The action, as a binding or a menu names it.
            default_namespace: Where an action without a namespace runs.
            namespaces: Named namespaces.

        Returns:
            True when the action ran or was answered; False when nothing handled it.
        """
        reason = self._off_tab(action)
        if reason is not None:
            self.say(reason, "warning")
            return True
        return await super().run_action(action, default_namespace, namespaces)

    def _off_tab(self, action: str | ParsedAction) -> str | None:
        """Return why key action `action` does nothing on the tab in front, or None when it may run."""
        shown = self._shown()
        if not isinstance(action, str) or shown is None or self._keys_held():
            return None
        return tab_refusal(action.removeprefix("app."), shown.tab)

    def action_find(self) -> None:
        """Open the shown tab's find bar, which narrows its rows as the owner types."""
        shown = self._shown()
        if shown is not None:
            shown.open_find()

    def action_help(self) -> None:
        """Show every key."""
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())

    def action_chord(self, name: str) -> None:
        """Open the two-key menu `name` and run the action its second key chose.

        Args:
            name: The menu's name in `keys.CHORDS`.
        """
        self.push_screen(ChordMenu(MENUS[name].title, CHORDS[name]), self._chosen)

    def _chosen(self, action: str | None) -> None:
        """Run the action a menu's second key chose; None means it was cancelled."""
        if action is not None:
            self.call_later(self.run_action, action)

    def action_scroll_detail(self, direction: int) -> None:
        """Scroll the shown tab's detail panel a few lines.

        Args:
            direction: 1 scrolls down, -1 up.
        """
        shown = self._shown()
        if shown is not None:
            shown.pane().scroll_lines(direction * SCROLL_LINES)

    def action_show_menu(self) -> None:
        """Open the shown tab's `v` menu; `run_action` answers `v` on a tab without one."""
        shown = self._shown()
        if shown is not None:
            self.action_chord(shown.show_menu())

    def action_next_yours(self) -> None:
        """Move to the next row of the owner's, wrapping around."""
        self._step_yours(1)

    def action_previous_yours(self) -> None:
        """Move to the previous row of the owner's, wrapping around."""
        self._step_yours(-1)

    def _step_yours(self, step: int) -> None:
        """Move the shown tab's cursor `step` to a row of the owner's, or say why it cannot."""
        shown = self._shown()
        reason = shown.step_yours(step) if shown is not None else None
        if reason:
            self.say(reason, "warning")

    def action_open_selected(self) -> None:
        """Open the project of the row under the cursor, as Enter does."""
        self.open_selected()

    def _table(self) -> DataTable | None:
        """Return the shown screen's focused table, or None with no list screen."""
        shown = self._shown()
        return shown.table() if shown is not None else None

    def action_cursor_down(self) -> None:
        """Move the cursor down one row, as `j`."""
        table = self._table()
        if table is not None:
            table.action_cursor_down()

    def action_cursor_up(self) -> None:
        """Move the cursor up one row, as `k`."""
        table = self._table()
        if table is not None:
            table.action_cursor_up()

    def action_page_up(self) -> None:
        """Move the cursor up a page."""
        table = self._table()
        if table is not None:
            table.action_page_up()

    def action_page_down(self) -> None:
        """Move the cursor down a page."""
        table = self._table()
        if table is not None:
            table.action_page_down()

    def _move_by(self, rows: int) -> None:
        """Move the cursor `rows` rows, clamped to the table."""
        table = self._table()
        if table is not None and table.row_count:
            table.move_cursor(row=max(0, min(table.cursor_row + rows, table.row_count - 1)))

    def action_half_page_up(self) -> None:
        """Move the cursor up half a page."""
        table = self._table()
        self._move_by(-max(1, (table.size.height if table else 2) // 2))

    def action_half_page_down(self) -> None:
        """Move the cursor down half a page."""
        table = self._table()
        self._move_by(max(1, (table.size.height if table else 2) // 2))

    def action_cursor_top(self) -> None:
        """Move the cursor to the first row."""
        self._move_by(-1_000_000)

    def action_cursor_bottom(self) -> None:
        """Move the cursor to the last row."""
        self._move_by(1_000_000)
