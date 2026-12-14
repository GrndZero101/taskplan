"""What the detail panel shows for a task, with no Textual: fields, the action row, the runbook.

The flow: a screen asks `task_view` for the row's task, or `text_view` for any other row, and
hands the `PanelView` to `detail_panel.DetailPanel`. `task_view` builds, in order:

- the title line, `PROJECT:ID · Title`;
- `header_fields`: the same labels for every item of a kind, `-` for a value it lacks; `waits`
  words what holds the task as `tp mine` does (`queue.hold_label`, `render.queue.waits_label`);
- `offers`: one `Offer` per act key of `keys.KEYS`, in table order, refused with the sentence the
  key itself would say, since both ask the same `selection` function (`_BUILDERS`);
  `action_row` lists the offered ones; `offer_command` is the `tp` command of the first offered
  state-changing key (`COMMAND_KEYS`: `a`, `d`, `n`, `u`, `x`), which `Y` and the copy menu's `c`
  copy and the runbook's last line shows, and none of the three appears without one: `Y` is
  refused with `NO_COMMAND` (`_without_command`);
- the runbook: the description with a `**[n]**` line before each code block (`runbook`),
  then its open questions, a failed verify's tail and the command (`_extras`).

The app's copy menu is `copy_chords` over the same runbook, and `copy_note` the line it says after
a copy. The Space menu lists `menu_lines(offers)`, and runs `action_of(key)` for an offered one.
"""

import dataclasses
import re
import shlex
from collections.abc import Callable, Mapping
from datetime import datetime
from functools import partial

from ..actions import Answer, Open, Request
from ..frees import frees_counts
from ..launching import Target, task_links
from ..models import Kind, Status, Task, utc_now
from ..parked import is_parked, is_parked_milestone
from ..progress import percent_of
from ..questions import open_questions
from ..queue import hold_label
from ..render.queue import waits_label
from ..status_dates import dates_text
from ..taskstate import State, frontier, state_of
from ..transitions import children_of, effective_owner, open_children
from ..waits import WaitState, held_entries
from . import selection
from .data import Snapshot
from .keys import KEYS, Chord, Group, Key
from .runbook import Runbook, runbook_of
from .selection import Selected

NONE = "-"
SPACE_HINT = "· Space: all"
NO_LINKS = "no links"
NO_BLOCKS = "this task's runbook has no code block to send"
NO_COMMAND = "no command for this row"
CHORD_WIDTH = 40
NOTE_WIDTH = 80
COPY_KEYS = 9
_TAIL_LINES = 8
_MENU_ACTION = "all_actions"
_FILL_IN = "TEXT"
_COPY_COMMAND = "copy_command"  # the action of `Y`, refused when there is no command to copy
# The keys whose request is the task's command, as `Y` copies it, in the order they are tried.
COMMAND_KEYS = ("a", "d", "n", "u", "x")

# The `selection` function each act key runs; a key not here is never refused and has no request.
_BUILDERS: dict[str, Callable[[Selected], object]] = {
    "a": selection.approve,
    "d": selection.done,
    "n": selection.answers,
    "N": selection.note,
    "u": selection.unblock,
    "f": selection.focus,
    "x": selection.fixes,
    "t": partial(selection.open_, target=Target.terminal),
    "o": partial(selection.open_, target=Target.browser),
    "A": partial(selection.open_, target=Target.claude),  # the agent menu; Claude is its one tool
}


@dataclasses.dataclass(frozen=True)
class Offer:
    """One act key on the selected item: its key, what it does, and why it would refuse, if so."""

    key: str
    label: str
    refusal: str | None


@dataclasses.dataclass(frozen=True)
class PanelView:
    """What the detail panel shows: a task's parts, or, for any other row, only `text`."""

    title: str
    fields: list[tuple[str, str]]
    row: str
    runbook: Runbook | None
    text: str | None
    task_key: str = ""  # the task's qualified id; its code blocks' bars copy from it


def text_view(text: str) -> PanelView:
    """Return a panel that shows only `text`: a project's summary, or why a row has no task.

    Args:
        text: The text to show.

    Returns:
        The panel's view.
    """
    return PanelView("", [], "", None, text)


def _act_keys() -> list[Key]:
    """Return the act keys of the key table, in order, without the Space menu itself."""
    return [key for key in KEYS if key.group is Group.act and key.action != _MENU_ACTION]


def _key_name(key: Key) -> str:
    """Return the first key name of `key`, which the action row writes."""
    return key.keys.split(",")[0]


def _label(key: Key, links: int) -> str:
    """Return what `key` does, in lower case; `o` counts the links."""
    if _key_name(key) == "o" and links:
        return f"links ({links})"
    return key.help[:1].lower() + key.help[1:]


def _refusal(selected: Selected, name: str, links: int) -> str | None:
    """Return the sentence key `name` would say on `selected`, or None when it would act."""
    if name == "o" and not links:
        return NO_LINKS
    if name == "s" and not runbook_of(selected.task).blocks:
        return NO_BLOCKS
    build = _BUILDERS.get(name)
    built = build(selected) if build is not None else None
    return built if isinstance(built, str) else None


def offers(selected: Selected, links: int) -> list[Offer]:
    """Return every act key on `selected`, in table order, each refused as the key would be.

    Args:
        selected: The task under the cursor.
        links: How many links its description has; `o` is refused with none.

    Returns:
        One `Offer` per act key; `c`, `N` and `p` are never refused, and `Y` only when no
        offered key makes the task's command.
    """
    found: list[Offer] = []
    for key in _act_keys():
        name = _key_name(key)
        found.append(Offer(name, _label(key, links), _refusal(selected, name, links)))
    if offer_command(selected, found) is not None:
        return found
    return _without_command(found)


def _without_command(found: list[Offer]) -> list[Offer]:
    """Return `found` with `Y` refused, for a task with no command to copy."""
    copy_keys = {_key_name(key) for key in _act_keys() if key.action == _COPY_COMMAND}
    refused: list[Offer] = []
    for offer in found:
        kept = dataclasses.replace(offer, refusal=NO_COMMAND) if offer.key in copy_keys else offer
        refused.append(kept)
    return refused


def action_row(found: list[Offer]) -> str:
    """Return the offered keys as one line, `d done  N note  …`, then `· Space: all`.

    Args:
        found: The offers, as `offers` returns them.

    Returns:
        The action row.
    """
    parts = [f"{offer.key} {offer.label}" for offer in found if offer.refusal is None]
    return "  ".join([*parts, SPACE_HINT])


def menu_lines(found: list[Offer]) -> list[str]:
    """Return the Space menu's lines: `key label`, or `key label: refusal` for a refused key.

    Args:
        found: The offers, as `offers` returns them.

    Returns:
        One line per offer, in order.
    """
    lines: list[str] = []
    for offer in found:
        line = f"{offer.key} {offer.label}"
        lines.append(line if offer.refusal is None else f"{line}: {offer.refusal}")
    return lines


def action_of(name: str) -> str:
    """Return the action key `name` runs, as the key table declares it.

    Args:
        name: A key name, as an `Offer` carries it.

    Returns:
        The key's action string.

    Raises:
        KeyError: When no act key has that name.
    """
    for key in _act_keys():
        if _key_name(key) == name:
            return key.action
    message = f"no act key {name!r} in keys.KEYS; pass an Offer's key"
    raise KeyError(message)


def _request(selected: Selected, name: str) -> Request | Open | None:
    """Return the request key `name` would make, text to fill in shown as `TEXT`; None if none."""
    build = _BUILDERS.get(name)
    built = build(selected) if build is not None else None
    if isinstance(built, list):
        built = built[0] if built else None
    if isinstance(built, Answer):
        return dataclasses.replace(built, text=_FILL_IN)
    if isinstance(built, Request | Open):
        return built
    return None


def command_line(request: Request | Open) -> str:
    """Return the `tp` command of `request`, quoted for a shell.

    Args:
        request: The request.

    Returns:
        The command line, starting `tp`.
    """
    return shlex.join(["tp", *request.argv()])


def offer_command(selected: Selected, found: list[Offer]) -> str | None:
    """Return the `tp` command of the first offered key that does the task's work.

    Only the state-changing keys supply it, in `COMMAND_KEYS` order: `a`, `d`, `n`, `u`, `x`.
    A note, focus, priority or launch is never the task's command.

    Args:
        selected: The task under the cursor.
        found: Its offers.

    Returns:
        The command line, or None when none of those keys is offered.
    """
    offered = {offer.key for offer in found if offer.refusal is None}
    for name in COMMAND_KEYS:
        if name not in offered:
            continue
        request = _request(selected, name)
        if request is not None:
            return command_line(request)
    return None


def _cut(text: str, width: int) -> str:
    """Return `text` cut to `width` characters, its last one `…` when cut."""
    return text if len(text) <= width else f"{text[: width - 1]}…"


def _held(selected: Selected, snapshot: Snapshot) -> Mapping[str, list[WaitState]]:
    """Return the unmet waits of the task's project, from the snapshot when it has the project."""
    project = snapshot.projects.get(selected.project)
    return project.unmet if project is not None else selected.unmet


def _waits(task: Task, tasks: Mapping[str, Task], unmet: Mapping[str, list[WaitState]]) -> str:
    """Return what holds `task`, as `tp mine` words it, or `-` when nothing does."""
    held = held_entries(unmet)
    state = state_of(task, tasks, held)
    label = hold_label(task, state, tasks, held)
    if label:
        return label
    if state is not State.waiting:
        return NONE
    start = [*task.depends_on, *open_children(task, tasks)]
    return waits_label(frontier(start, tasks, held))


def _state(task: Task, tasks: Mapping[str, Task], unmet: Mapping[str, list[WaitState]]) -> str:
    """Return the task's status, then its state when that says more: `todo · waiting`."""
    state = state_of(task, tasks, held_entries(unmet))
    word = "yours" if state is State.human else str(state).replace("_", " ")
    status = str(task.status)
    return status if word == status else f"{status} · {word}"


def _deps(task: Task, tasks: Mapping[str, Task]) -> str:
    """Return each dependency id, `✓` after one that is done; `-` with none."""
    marked: list[str] = []
    for dep_id in task.depends_on:
        dep = tasks.get(dep_id)
        done = dep is not None and dep.status is Status.done
        marked.append(f"{dep_id} ✓" if done else dep_id)
    return ", ".join(marked) or NONE


def _milestone(task: Task, tasks: Mapping[str, Task]) -> str:
    """Return the task's milestone id and title, the title cut; `-` in none."""
    if not task.parent:
        return NONE
    parent = tasks.get(task.parent)
    if parent is None:
        return task.parent
    return f"{task.parent} {_cut(parent.title, CHORD_WIDTH)}"


def _task_fields(selected: Selected, unmet: Mapping[str, list[WaitState]]) -> list[tuple[str, str]]:
    """Return the fields of a task or checkpoint."""
    task, tasks = selected.task, selected.tasks
    frees = frees_counts(tasks).get(task.id)
    return [
        ("kind", str(task.kind)),
        ("who", str(effective_owner(task))),
        ("state", _state(task, tasks, unmet)),
        ("frees", NONE if frees is None else str(frees)),
        ("milestone", _milestone(task, tasks)),
        ("deps", _deps(task, tasks)),
        ("waits", _waits(task, tasks, unmet)),
        ("verify", _cut(task.verify, NOTE_WIDTH) if task.verify else NONE),
    ]


def _milestone_fields(
    selected: Selected, unmet: Mapping[str, list[WaitState]]
) -> list[tuple[str, str]]:
    """Return the fields of a milestone: state with percent and focus, children, waits, verify.

    The Parked milestone has no percent: it reads `parked`, with how many tasks it holds.
    """
    task, tasks = selected.task, selected.tasks
    if is_parked_milestone(task):
        held = [child for child in children_of(task.id, tasks) if is_parked(child)]
        return [
            ("state", str(State.parked)),
            ("children", f"{len(held)} parked" if held else NONE),
        ]
    work = [
        child
        for child in children_of(task.id, tasks)
        if child.kind is not Kind.milestone
        and child.status is not Status.cancelled
        and not is_parked(child)
    ]
    done = sum(1 for child in work if child.status is Status.done)
    percent = percent_of(done, len(work))
    state = [_state(task, tasks, unmet), NONE if percent is None else f"{percent}%"]
    if task.focus:
        state.append("focus")
    return [
        ("state", " · ".join(state)),
        ("children", f"{done}/{len(work)} done" if work else NONE),
        ("waits", _waits(task, tasks, unmet)),
        ("verify", _cut(task.verify, NOTE_WIDTH) if task.verify else NONE),
    ]


def header_fields(
    selected: Selected, snapshot: Snapshot, now: datetime | None = None
) -> list[tuple[str, str]]:
    """Return the panel's labelled values, the same labels for every item of a kind.

    Args:
        selected: The item under the cursor.
        snapshot: The loaded projects, for what holds the item in other projects.
        now: The time the dates line measures ages to; the current time when `None`.

    Returns:
        For a task or checkpoint `kind`, `who`, `state`, `frees`, `milestone`, `deps`, `waits`,
        `verify`; for a milestone `state`, `children`, `waits`, `verify`; then `dates` for
        every item but the Parked milestone. A missing value is `-`.
    """
    unmet = _held(selected, snapshot)
    task = selected.task
    if task.kind is Kind.milestone:
        fields = _milestone_fields(selected, unmet)
        if is_parked_milestone(task):
            return fields
    else:
        fields = _task_fields(selected, unmet)
    return [*fields, ("dates", dates_text(task, now or utc_now()))]


def _fenced(text: str) -> str:
    """Return `text` in a fence longer than any run of backticks inside it."""
    runs = [len(run) for run in re.findall(r"`+", text)]
    fence = "`" * max(3, max(runs, default=0) + 1)
    return f"{fence}\n{text}\n{fence}"


def _extras(task: Task, command: str | None) -> list[str]:
    """Return the runbook's last parts: open questions, a failed verify's tail, the command."""
    parts = [f"Q{question.n}: {question.text}" for question in open_questions(task)]
    last = task.last_verify
    if last is not None and last.exit_code != 0 and last.output_tail.strip():
        tail = "\n".join(last.output_tail.strip().splitlines()[-_TAIL_LINES:])
        parts += [f"Last verify failed (exit {last.exit_code}):", _fenced(tail)]
    if command is not None:
        parts.append(f"`$ {command}`")
    return parts


def task_view(snapshot: Snapshot, selected: Selected, extra: str = "") -> PanelView:
    """Return the panel for a task: title, fields, action row, and its numbered runbook.

    Args:
        snapshot: The loaded projects.
        selected: The task under the cursor.
        extra: Markdown to end the runbook with, such as the Unlock tab's chain command.

    Returns:
        The panel's view.
    """
    task = selected.task
    found = selected_offers(selected)
    runbook = runbook_of(task)
    parts = [runbook.markdown, *_extras(task, offer_command(selected, found)), extra]
    markdown = "\n\n".join(part for part in parts if part)
    title = f"{selected.project}:{task.id} · {task.title}"
    fields = header_fields(selected, snapshot)
    shown = Runbook(markdown, runbook.blocks)
    return PanelView(
        title, fields, action_row(found), shown, None, selection.qualified_id(selected)
    )


def selected_offers(selected: Selected) -> list[Offer]:
    """Return the offers on `selected`, counting the links in its description.

    Args:
        selected: The task under the cursor.

    Returns:
        Its offers, as the action row shows them.
    """
    return offers(selected, len(task_links(selected.task.description)))


def selected_command(selected: Selected) -> str | None:
    """Return the task's work command on `selected`, as `Y` copies it (`offer_command`).

    Args:
        selected: The task under the cursor.

    Returns:
        The command line, or None when no offered key makes one.
    """
    return offer_command(selected, selected_offers(selected))


def copy_chords(
    runbook: Runbook, qualified: str, command: str | None, steps: list[Chord]
) -> list[Chord]:
    """Return the copy menu: the marker's steps, a key per block up to nine, the id, the command.

    Args:
        runbook: The task's numbered runbook.
        qualified: The task's qualified id.
        command: The task's work command (`selected_command`), or None.
        steps: The `j`, `k`, `c` and `h` keys, from `block_marker.step_chords`.

    Returns:
        `steps` when there are blocks, `1`-`9` labelled with each block's first line cut to 40
        characters, `i`, and `m` when there is a command.
    """
    chords: list[Chord] = list(steps) if runbook.blocks else []
    for number, block in enumerate(runbook.blocks[:COPY_KEYS], start=1):
        first = block.split("\n")[0]
        chords.append(Chord(str(number), f"copy_block({number})", _cut(first, CHORD_WIDTH)))
    chords.append(Chord("i", "copy_id", qualified))
    if command is not None:
        chords.append(Chord("m", "copy_command", command))
    return chords


def copy_note(what: str, text: str | None) -> str:
    """Return the note after a copy, naming what was copied on one line.

    Args:
        what: What was copied: an id, a command, or `block N`.
        text: The text copied, when `what` does not already say it.

    Returns:
        `copied WHAT`, or `copied WHAT: FIRST LINE…`, cut to one line.
    """
    subject = what if text is None else f"{what}: {text}"
    lines = subject.strip().splitlines() or [""]
    first = lines[0] if len(lines) == 1 else f"{lines[0]}…"
    return _cut(f"copied {first}", NOTE_WIDTH)
