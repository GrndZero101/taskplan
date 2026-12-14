"""The `tp ui` app: every registered project, the owner's queue across them, and acting on it.

`TpApp` is `nav_app.NavApp`, which holds the tabs, the history, the cursor keys and the notes,
plus everything a key does to the selected task, a request a real `tp` command makes (see
`bindings.ACTION_KEYS` and the parity test). `T` and Enter open the row's project in tab 3
(`action_tree`); `U` (`action_unlock`) opens tab 4 on the selected row's task, or on the Projects
row's focused milestone (`_unlock_focus`). The view keys set the shown tab's sort, filter or folds
(`action_sort_projects`, `action_show_projects`, `action_show_tree`, `action_fold`), and `v a` on
Mine lists or counts the agents' work (`action_toggle_agents`); `w` goes to Mine on the task that
frees the most (`action_waiting`).

An action key asks `selection` for its request; a sentence back means the key does not apply, and
is shown. Approve, done and unblock ask first (`widgets.Confirm`); answer and note ask for text
(`widgets.TextPrompt`), except that answering a decision offers its choices (`decision_rows.picks`,
`_picked`), a custom answer then asking for text; priority and fix pick from a list (`widgets.Choice`). Space
(`action_all_actions`) lists every act key's `Offer`, a refused one with its reason; picking an
offered one runs its key's action (`detail_view.action_of`). `c`, or `y`, (`action_copy_menu`)
opens a `ChordMenu` of `detail_view.copy_chords`, and `s` one of `send_actions.send_chords`; both
start with the block keys of `block_actions.menu_steps`. The copies themselves are
`copy_actions`, the step keys `block_actions`, and `t`, `o` and `A c` launch through
`launch_actions`. `r` reads every project again (`action_reload`).

`_execute` keeps an `Acting`: the request, the tab it came from, Mine's "Yours now" keys and the
project's ready set (`advance`), then `_run` runs it in a thread through the injected `runner`
(`actions.run`), with the project's own `Runtime`. `_finished` re-reads that one project
(`data.reload_project`) and says the outcome: the refusal, or `advance.outcome_note` with what the
action freed. When `advance.should_advance` (it came from Mine, took the item out of the owner's
list, Mine is still in front, and its cursor, read before the re-read, is still on the acted row),
`_advance` lands Mine's cursor on the row that took its place (`advance.advance_over`, over the
rows the find bar keeps); otherwise the tab in front re-reads with its cursor kept. Every other tab
re-reads its rows when it comes back to the front.
"""

import dataclasses
import subprocess
from collections.abc import Iterable
from functools import partial
from typing import ClassVar

from loguru import logger
from textual import work
from textual.app import SystemCommand
from textual.binding import BindingType
from textual.screen import Screen

from .. import actions
from ..decisions import is_decision
from ..errors import TpError
from ..launching import Target
from ..project_sync import ProjectSync
from ..registry_check import EntryState
from . import selection
from .advance import (
    acted_id,
    advance_over,
    freed,
    now_keys,
    outcome_note,
    ready_ids,
    should_advance,
    verb_of,
    verified,
)
from .block_actions import copy_step, menu_steps, send_step
from .block_marker import NO_HOVERED
from .copy_actions import copy_block, copy_command, copy_id
from .data import ProjectSnapshot
from .decision_rows import Pick, picks
from .detail_view import (
    NO_BLOCKS,
    Offer,
    action_of,
    command_line,
    copy_chords,
    menu_lines,
    selected_command,
    selected_offers,
)
from .history import Step
from .insights import build_insights
from .insights_screen import InsightsScreen
from .keymap import ChordMenu, app_bindings
from .keys import KEYS, MENUS, Tab
from .launch_actions import launch
from .mine_screen import MineScreen
from .nav_app import NavApp
from .overview import NOTHING_WAITS, focused_milestone
from .palette import palette_entries
from .project_rows import TreeFilter
from .project_screen import PROJECT_HINT, ProjectScreen
from .projects_screen import ProjectsScreen
from .rows import error_text
from .runbook import runbook_of
from .selection import Selected, qualified_id
from .send_actions import send_block, send_chords
from .sorting import Order, ProjectsShow
from .sync_marks import sync_note
from .sync_states import listed_states
from .widgets import Choice, Confirm, TextPrompt

PRIORITIES = ["0 (highest)", "1", "2", "3"]


@dataclasses.dataclass(frozen=True)
class Acting:
    """A request on its way: where it came from, and what Mine and its project held before it."""

    request: actions.Request
    origin: Tab | None  # the tab in front when it started; None with no list screen
    before: tuple[str, ...]  # Mine's "Yours now" keys, those it shows when Mine is in front
    ready: frozenset[str]  # the project's tasks an agent could take


def _ready_in(project: ProjectSnapshot | None) -> frozenset[str]:
    """Return the ready ids of `project`, or none for a project that is not loaded."""
    return ready_ids(project) if project is not None else frozenset()


class TpApp(NavApp):
    """Every project, the owner's queue, the selected row's detail, and a key per human action."""

    CSS_PATH = "tp.tcss"
    TITLE = "tp: what waits on you"
    BINDINGS: ClassVar[list[BindingType]] = app_bindings(KEYS)

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        """List Textual's commands, then every tp ui action, in the Ctrl+P palette.

        Args:
            screen: The screen the palette was opened over.

        Yields:
            Each command, which runs its key's action as pressing the key would.
        """
        yield from super().get_system_commands(screen)
        for entry in palette_entries():
            yield SystemCommand(entry.title, entry.keys, partial(self.run_action, entry.action))

    def _confirm(self, request: actions.Request) -> None:
        """Ask before running `request`."""
        self.push_screen(
            Confirm(f"Run {command_line(request)}?"), partial(self._confirmed, request)
        )

    def _confirmed(self, request: actions.Request, ok: bool | None) -> None:  # noqa: FBT001 - a dialog's result
        """Run `request` when the owner said yes."""
        if ok:
            self._execute(request)

    def action_approve(self) -> None:
        """Approve the selected checkpoint, after asking."""
        current = self._acting_on()
        request = self._take(selection.approve(current)) if current else None
        if request is not None:
            self._confirm(request)

    def action_done(self) -> None:
        """Finish the owner's own selected task, after asking."""
        current = self._acting_on()
        request = self._take(selection.done(current)) if current else None
        if request is not None:
            self._confirm(request)

    def action_unblock(self) -> None:
        """Unblock the selected task, after asking."""
        current = self._acting_on()
        request = self._take(selection.unblock(current)) if current else None
        if request is not None:
            self._confirm(request)

    def action_focus_milestone(self) -> None:
        """Focus the selected task's milestone, or clear its focus."""
        current = self._acting_on()
        request = self._take(selection.focus(current)) if current else None
        if request is not None:
            self._execute(request)

    def action_note(self) -> None:
        """Add a note to the selected task."""
        current = self._acting_on()
        if current is None:
            return
        request = selection.note(current)
        prompt = TextPrompt(f"Note on {qualified_id(current)}")
        self.push_screen(prompt, partial(self._with_text, request))

    def _with_text(self, request: actions.Answer | actions.AddNote, text: str | None) -> None:
        """Run `request` with the text typed, unless none was."""
        if text:
            self._execute(dataclasses.replace(request, text=text))

    def action_answer(self) -> None:
        """Answer an open question on the selected task, picking it first when there are several."""
        current = self._acting_on()
        asked = self._take(selection.answers(current)) if current else None
        if not asked or current is None:
            return
        if len(asked) == 1:
            self._ask_text(current, asked, 0)
            return
        labels = [f"Q{one.number}" for one in asked]
        self.push_screen(Choice("Which question?", labels), partial(self._ask_text, current, asked))

    def _ask_text(self, current: Selected, asked: list[actions.Answer], index: int | None) -> None:
        """Ask for the answer to `asked[index]`; a decision offers its choices instead."""
        if index is None:
            return
        request = asked[index]
        task = actions.qualified(request.project, request.task)
        question = current.task.questions[request.number - 1]
        if is_decision(question):
            found = picks(request.project, request.task, question)
            labels = [pick.label for pick in found]
            title = f"Decide Q{request.number} on {task}: {question.text}"
            self.push_screen(Choice(title, labels), partial(self._picked, found))
            return
        prompt = TextPrompt(f"Answer Q{request.number} on {task}")
        self.push_screen(prompt, partial(self._with_text, request))

    def _picked(self, found: list[Pick], index: int | None) -> None:
        """Run the decision's choice picked; a custom answer asks for its text first."""
        if index is None:
            return
        request = found[index].request
        if isinstance(request, actions.Decide):
            self._execute(request)
            return
        task = actions.qualified(request.project, request.task)
        prompt = TextPrompt(f"Answer Q{request.number} on {task}")
        self.push_screen(prompt, partial(self._with_text, request))

    def action_priority(self) -> None:
        """Set the selected task's priority, picked from 0 to 3."""
        current = self._acting_on()
        if current is not None:
            self.push_screen(Choice("Priority", PRIORITIES), partial(self._prioritised, current))

    def _prioritised(self, current: Selected, index: int | None) -> None:
        """Run the priority picked."""
        if index is not None:
            self._execute(selection.priority(current, index))

    def action_fix(self) -> None:
        """Fix a dependency on a cancelled task, picking the fix."""
        current = self._acting_on()
        fixes = self._take(selection.fixes(current)) if current else None
        if fixes:
            labels = [command_line(fix) for fix in fixes]
            self.push_screen(Choice("Fix", labels), partial(self._fixed, fixes))

    def _fixed(self, fixes: list[actions.FixDependency], index: int | None) -> None:
        """Run the fix picked."""
        if index is not None:
            self._execute(fixes[index])

    def action_copy_menu(self) -> None:
        """Open the copy menu: the runbook's code blocks, the task id, and its command."""
        current = self._acting_on()
        if current is None:
            return
        qualified = qualified_id(current)
        steps = menu_steps(self, current, "copy")
        runbook = runbook_of(current.task)
        chords = copy_chords(runbook, qualified, selected_command(current), steps)
        self.push_screen(ChordMenu(MENUS["copy"].title, chords), self._chosen)

    def action_send_menu(self) -> None:
        """Open the send menu: the runbook's code blocks, each pasted into the shell pane."""
        current = self._acting_on()
        if current is None:
            return
        chords = send_chords(runbook_of(current.task), menu_steps(self, current, "send"))
        if not chords:
            self.say(NO_BLOCKS, "warning")
            return
        self.push_screen(ChordMenu(MENUS["send"].title, chords), self._chosen)

    def action_send_block(self, number: int) -> None:
        """Paste code block `number` of the selected task's runbook into its shell pane.

        Args:
            number: The block's number, from 1, as the detail panel shows it.
        """
        current = self._acting_on()
        if current is not None:
            send_block(self, current, number)

    def action_send_step(self, step: str) -> None:
        """Send the next, previous or current block, by the current-block marker, to the shell pane.

        Args:
            step: `next`, `previous` or `current`.
        """
        current = self._acting_on()
        if current is not None:
            send_step(self, current, step)

    def action_copy_step(self, step: str) -> None:
        """Copy the next, previous or current block of the runbook, by the current-block marker.

        Args:
            step: `next`, `previous` or `current`.
        """
        current = self._acting_on()
        if current is not None:
            copy_step(self, current, step)

    def action_no_hovered_block(self) -> None:
        """Say that `h` found no code block under the mouse or in the selection."""
        self.say(NO_HOVERED, "warning")

    def action_all_actions(self) -> None:
        """List every action on the selected task, a refused one with its reason, and run one."""
        current = self._acting_on()
        if current is None:
            return
        found = selected_offers(current)
        title = f"Actions on {qualified_id(current)}"
        self.push_screen(Choice(title, menu_lines(found)), partial(self._offer_picked, found))

    def _offer_picked(self, found: list[Offer], index: int | None) -> None:
        """Run the action picked from the Space menu, or say why it is refused."""
        if index is None:
            return
        offer = found[index]
        if offer.refusal is not None:
            self.say(offer.refusal, "warning")
            return
        self.call_later(self.run_action, action_of(offer.key))

    def action_toggle_agents(self) -> None:
        """List the agents' work on Mine, or count it on one line again."""
        shown = self._shown()
        if isinstance(shown, MineScreen):
            shown.toggle_agents()

    def action_show_tree(self, show: str) -> None:
        """Show what filter `show` shows on the project tab, the tab in front.

        Args:
            show: The filter's name, a `TreeFilter` value.
        """
        shown = self._shown()
        if isinstance(shown, ProjectScreen):
            shown.set_show(TreeFilter(show))

    def action_sort_projects(self, order: str) -> None:
        """Sort the Projects tab by `order`, or reverse it when it already is; it keeps the sort.

        Args:
            order: The order's name, an `Order` value.
        """
        shown = self._shown()
        if isinstance(shown, ProjectsScreen):
            shown.set_sort(Order(order))

    def action_show_projects(self, show: str) -> None:
        """Make the Projects tab list the projects `show` names; it keeps the choice.

        Args:
            show: The filter's name, a `ProjectsShow` value.
        """
        shown = self._shown()
        if isinstance(shown, ProjectsScreen):
            shown.set_show(ProjectsShow(show))

    def action_waiting(self) -> None:
        """Go to Mine with the cursor on the task that frees the most, or say nothing waits."""
        shown = self._shown()
        if not isinstance(shown, ProjectsScreen):
            return
        target = shown.waiting_target()
        if target is None:
            self.say(NOTHING_WAITS)
            return
        self.go(Step(Tab.mine), cursor=target)

    def action_insights(self) -> None:
        """Open the insights panel over the tab in front: the Projects tab's show, else every one."""
        if isinstance(self.screen, InsightsScreen):
            return
        shown = self._shown()
        show = shown.show if isinstance(shown, ProjectsScreen) else ProjectsShow.tracked
        insights = build_insights(self.snapshot, show)
        self.push_screen(InsightsScreen(insights), self._open_insight)

    def _open_insight(self, target: str | None) -> None:
        """Open Mine on the item the insights panel closed with, if any."""
        if target is not None:
            self.go(Step(Tab.mine), cursor=target)

    def action_fold(self) -> None:
        """Fold the group on Projects, or the milestone on the project tab, under the cursor."""
        shown = self._shown()
        if shown is not None:
            shown.fold()

    def action_unfold(self) -> None:
        """Unfold the group on Projects, or the milestone on the project tab, under the cursor."""
        shown = self._shown()
        if shown is not None:
            shown.unfold()

    def action_copy_id(self) -> None:
        """Copy the selected task's qualified id."""
        current = self._acting_on()
        if current is not None:
            copy_id(self, current)

    def action_copy_command(self) -> None:
        """Copy the selected task's work command (`detail_view.selected_command`), if it has one."""
        current = self._acting_on()
        if current is not None:
            copy_command(self, current)

    def action_copy_block(self, number: int) -> None:
        """Copy code block `number` of the selected task's runbook, exactly as written.

        Args:
            number: The block's number, from 1, as the detail panel shows it.
        """
        current = self._acting_on()
        if current is not None:
            copy_block(self, current, number)

    def action_sync(self) -> None:
        """Fetch every project the tab lists off the screen's thread; the markers follow."""
        if self.syncing:
            self.say("a sync is already running", "warning")
            return
        states = listed_states(self.registry, self.snapshot)
        if not states:
            self.say("no registered project to fetch", "warning")
            return
        self.syncing = True
        self.say(f"fetching {len(states)} project{'' if len(states) == 1 else 's'}…")
        self._sync(states)

    @work(thread=True)
    def _sync(self, states: list[EntryState]) -> None:
        """Fetch each project in `states`, then hand the rows back to the screen's thread."""
        try:
            rows = self.syncer(states)
        except (OSError, subprocess.SubprocessError) as error:
            logger.exception("cannot sync the projects: {}", error)
            self.call_from_thread(self._sync_failed, error)
            return
        self.call_from_thread(self._synced, rows)

    def _synced(self, rows: list[ProjectSync]) -> None:
        """Keep the sync's rows, show their markers, and say how it went."""
        self.syncing = False
        self.synced = {row.name: row for row in rows}
        failed = any(row.outcome == "failed" for row in rows)
        self.say(sync_note(rows), "warning" if failed else "information")
        self._refresh()

    def _sync_failed(self, error: OSError | subprocess.SubprocessError) -> None:
        """Say the sync could not run, so `S` works again."""
        self.syncing = False
        self.say(f"sync failed: {error}", "error")

    def action_reload(self) -> None:
        """Read every project again."""
        self.reload_all()
        self.say("reloaded")

    def _execute(self, request: actions.Request) -> None:
        """Note where `request` came from and what Mine and its project held, then run it."""
        shown = self._shown()
        project = self.snapshot.projects.get(request.project or "")
        before = tuple(now_keys(self.snapshot))
        if isinstance(shown, MineScreen):  # the rows Mine shows, which the find bar may narrow
            showing = set(shown.row_keys())
            before = tuple(key for key in before if key in showing)
        origin = shown.tab if shown is not None else None
        self._run(Acting(request, origin, before, _ready_in(project)))

    @work(thread=True)
    def _run(self, acting: Acting) -> None:
        """Run the request off the screen's thread, then report and reload its project."""
        request = acting.request
        try:
            result = self.runner(self.runtime_for(request.project or ""), request)
        except TpError as error:
            self.log(f"{command_line(request)} refused: {error}")
            self.call_from_thread(self._finished, acting, None, error)
            return
        self.call_from_thread(self._finished, acting, result, None)

    def _finished(self, acting: Acting, result: object, error: TpError | None) -> None:
        """Re-read the project, say how the request went, and advance Mine or refresh the front."""
        request = acting.request
        project = request.project or ""
        shown = self._shown()
        cursor = shown.cursor_key() if shown is not None else None  # where the owner is now
        self.reload_one(project)
        if error is not None:
            self.say(error_text(error), "error")
            self._refresh()
            return
        freed_ids = freed(acting.ready, _ready_in(self.snapshot.projects.get(project)))
        note = outcome_note(
            acted_id(request), verb_of(request), verified(request, result), freed_ids
        )
        self.say(note)
        if not self._advance(acting, cursor):
            self._refresh()

    def _advance(self, acting: Acting, cursor: str | None) -> bool:
        """Land Mine's cursor on the row that took the acted one's place, when it should move.

        Returns:
            True when Mine was re-read with its cursor there; False to re-read the front as is.
        """
        if not should_advance(acting.origin, acting.request, self.current_mode, cursor):
            return False
        shown = self._shown()
        if shown is None:
            return False
        after = now_keys(self.snapshot)
        target = advance_over(acting.before, after, acted_id(acting.request), shown.kept_keys())
        if target is None:
            return False
        shown.aim_at(target)
        return True

    def action_tree(self) -> None:
        """Show the row's project in tab 3, as Enter does, or say it is already in front."""
        shown = self._shown()
        if isinstance(shown, ProjectScreen) and shown.project is None:
            self.say(f"no project is open here yet; {PROJECT_HINT}", "warning")
            return
        if isinstance(shown, ProjectScreen):
            self.say(f"already on {shown.project}'s Project screen", "warning")
            return
        self.open_selected()

    def action_unlock(self) -> None:
        """Open Unlock on the Projects row's focused milestone, or on the selected task."""
        shown = self._shown()
        if isinstance(shown, ProjectsScreen):
            self._unlock_focus(shown)
            return
        current = self._acting_on()
        if current is not None:
            self._open_unlock(qualified_id(current))

    def _unlock_focus(self, shown: ProjectsScreen) -> None:
        """Open Unlock on the project row's first focused milestone, or say why there is none."""
        key = shown.cursor_key()
        project = shown.project_at(key)
        if project is None:
            self.say(shown.refusal(key), "warning")
            return
        milestone = focused_milestone(self.snapshot.projects[project])
        if milestone is None:
            self.say(f"no focused milestone in {project}", "warning")
            return
        self._open_unlock(actions.qualified(project, milestone))

    def _open_unlock(self, target: str) -> None:
        """Walk from qualified id `target` in tab 4, a step of its own even when re-targeting."""
        self.go(Step(Tab.unlock, target))

    def action_launch(self, target: str) -> None:
        """Launch a terminal, a link or claude on the selected task; pick the link if several.

        Args:
            target: The launch target's name: terminal, browser or claude.
        """
        current = self._acting_on()
        if current is not None:
            launch(self, current, Target(target))
