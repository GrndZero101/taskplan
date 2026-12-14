"""Every key of `tp ui`, declared once as plain data; no Textual.

The flow: `KEYS` lists each key with its action, group and help line, and a short `footer` name
only if the footer shows it. `CHORDS` lists the second keys of each two-key menu, and `MENUS` says
which first key opens which menu and under which group the help lists it. `keymap` builds the
Textual bindings, the footer and the menus from these; `help_rows` flattens them for the `?`
screen; `bindings.ACTION_KEYS` and the parity test read `Key.act`. A key whose `tabs` leave out
the tab in front answers there with `tab_refusal`, naming the tabs it works on.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple


class Tab(StrEnum):
    """The five tabs of the app."""

    projects = "projects"
    mine = "mine"
    project = "project"
    unlock = "unlock"
    decisions = "decisions"


ALL_TABS: frozenset[Tab] = frozenset(Tab)

# How a sentence names each tab.
TAB_NAMES: dict[Tab, str] = {
    Tab.projects: "Projects",
    Tab.mine: "Mine",
    Tab.project: "Project",
    Tab.unlock: "Unlock",
    Tab.decisions: "Decisions",
}


class Group(StrEnum):
    """How the help screen groups keys, in the order it shows them."""

    tabs = "Tabs"
    move = "Move"
    search = "Find"
    view = "View"
    act = "Act"
    app = "App"


@dataclass(frozen=True)
class Key:
    """One command and the keys that run it; the first key is the one the footer shows."""

    keys: str  # Textual key names, comma-separated
    action: str
    group: Group
    help: str
    footer: str | None = None
    tabs: frozenset[Tab] = ALL_TABS
    act: str | None = None  # its key in `bindings.ACTION_KEYS`, when it makes a request
    footer_key: str | None = None  # how the footer writes the key, when not its own label
    footer_tabs: frozenset[Tab] | None = (
        None  # the tabs whose footer shows it, when not all of `tabs`
    )

    def in_footer(self, tab: Tab) -> bool:
        """Return whether the footer of `tab` shows this key.

        Args:
            tab: The tab on top.

        Returns:
            True when the key has a footer name and `tab` is one of its footer's tabs.
        """
        shown = self.tabs if self.footer_tabs is None else self.footer_tabs
        return self.footer is not None and tab in shown


@dataclass(frozen=True)
class Chord:
    """The second key of a two-key command, and the action it runs."""

    key: str  # one printable character
    action: str
    help: str


class Menu(NamedTuple):
    """What opens a chord menu: its first key, its help group and its title."""

    first: str
    group: Group
    title: str


_PROJECTS = frozenset({Tab.projects})
_FOLDING = frozenset({Tab.projects, Tab.project})  # the tabs where ← and → fold
LISTS = frozenset({Tab.projects, Tab.mine, Tab.unlock, Tab.decisions})  # Enter opens a project
_SHOWN = frozenset({Tab.projects, Tab.mine, Tab.project})  # the tabs with a `v` menu

KEYS: tuple[Key, ...] = (
    Key("1", "show_tab('projects')", Group.tabs, "Projects tab", footer="Tabs", footer_key="1-5"),
    Key("2", "show_tab('mine')", Group.tabs, "Mine tab"),
    Key("3", "show_tab('project')", Group.tabs, "Project tab"),
    Key("4", "show_tab('unlock')", Group.tabs, "Unlock tab"),
    Key("5", "show_tab('decisions')", Group.tabs, "Decisions tab"),
    Key("m", "mine", Group.tabs, "Mine"),
    Key(
        "escape",
        "back",
        Group.tabs,
        "Back to the last tab; on a narrowed tab, clear the find first",
    ),
    Key("up,k", "cursor_up", Group.move, "Up"),
    Key("down,j", "cursor_down", Group.move, "Down", footer="Move", footer_key="↑↓"),
    Key("pageup", "page_up", Group.move, "Page up"),
    Key("pagedown", "page_down", Group.move, "Page down"),
    Key("ctrl+u", "half_page_up", Group.move, "Half a page up"),
    Key("ctrl+d", "half_page_down", Group.move, "Half a page down"),
    Key("home", "cursor_top", Group.move, "Top"),
    Key("g", "chord('go')", Group.move, "Go to…"),
    Key("end,G", "cursor_bottom", Group.move, "Bottom"),
    Key(
        "shift+up",
        "scroll_detail(-1)",
        Group.move,
        "Scroll the detail up",
    ),
    Key(
        "shift+down",
        "scroll_detail(1)",
        Group.move,
        "Scroll the detail down (Windows Terminal passes both through)",
    ),
    Key("right_square_bracket", "next_yours", Group.move, "Next of yours"),
    Key("left_square_bracket", "previous_yours", Group.move, "Previous of yours"),
    Key(
        "left",
        "fold",
        Group.move,
        "Fold the group (Projects) or the milestone (project tab)",
        footer="Fold",
        tabs=_FOLDING,
        footer_key="←→",
        footer_tabs=frozenset({Tab.project}),  # Projects' footer is full; its ▾ and ▸ say it
    ),
    Key(
        "right",
        "unfold",
        Group.move,
        "Unfold the group (Projects) or the milestone (project tab)",
        tabs=_FOLDING,
    ),
    Key(
        "slash,ctrl+f",
        "find",
        Group.search,
        "Find: narrow the rows as you type; Esc clears it",
        footer="Find",
    ),
    Key("comma", "chord('sort')", Group.view, "Sort", footer="Sort", tabs=_PROJECTS),
    Key("v", "show_menu", Group.view, "Show", footer="Show", tabs=_SHOWN),
    Key("enter", "open_selected", Group.view, "Open project", footer="Open", tabs=LISTS),
    Key(
        "w",
        "waiting",
        Group.view,
        "Go to the task that frees the most",
        footer="Waiting",
        tabs=_PROJECTS,
    ),
    Key("i", "insights", Group.view, "Insights: progress, bottlenecks, what to do first"),
    Key("greater_than_sign", "widen_detail", Group.view, "Widen the detail pane"),
    Key("less_than_sign", "narrow_detail", Group.view, "Narrow the detail pane"),
    Key("z", "zoom_detail", Group.view, "Detail pane full width, or back"),
    Key("U", "unlock", Group.view, "Unlock"),
    Key("T", "tree", Group.view, "Open project"),
    Key("a", "approve", Group.act, "Approve", act="a"),
    Key("d", "done", Group.act, "Done", act="d"),
    Key("n", "answer", Group.act, "Answer, or settle a decision", act="n"),
    Key("N", "note", Group.act, "Note", act="N"),
    Key("u", "unblock", Group.act, "Unblock", act="u"),
    Key("f", "focus_milestone", Group.act, "Focus the milestone", act="f"),
    Key("p", "priority", Group.act, "Priority", act="p"),
    Key("x", "fix", Group.act, "Fix a dependency", act="x"),
    Key("t", "launch('terminal')", Group.act, "Terminal", act="t"),
    Key("o", "launch('browser')", Group.act, "Links", act="o"),
    Key("A", "chord('agent')", Group.act, "Agent…", act="A"),
    Key("c,y", "copy_menu", Group.act, "Copy…"),
    Key("s", "send_menu", Group.act, "Send a block to the shell pane…"),
    Key("Y", "copy_command", Group.act, "Copy command"),
    Key("space", "all_actions", Group.act, "Every action, and why one would be refused"),
    Key("r,f5", "reload", Group.app, "Reload"),
    Key(
        "S",
        "sync",
        Group.app,
        "Sync: git fetch every project; mark ahead, behind, dirty",
        tabs=_PROJECTS,
    ),
    Key("question_mark,f1", "help", Group.app, "All keys", footer="All keys"),
    Key("q", "quit", Group.app, "Quit", footer="Quit"),
    Key("ctrl+p", "command_palette", Group.app, "Command palette"),
)

CHORDS: dict[str, tuple[Chord, ...]] = {
    "go": (Chord("g", "cursor_top", "Top"),),
    "sort": (
        Chord("g", "sort_projects('group')", "By group"),
        Chord("n", "sort_projects('name')", "By name"),
        Chord("c", "sort_projects('complete')", "By % complete"),
        Chord("y", "sort_projects('yours')", "By work waiting on you"),
        Chord("a", "sort_projects('agents')", "By agent work ready"),
        Chord("b", "sort_projects('blocked')", "By blocked and held"),
    ),
    "show-projects": (
        Chord("t", "show_projects('tracked')", "Tracked projects"),
        Chord("o", "show_projects('yours')", "Only those waiting on you"),
        Chord("a", "show_projects('all')", "Everything, untracked too"),
    ),
    "show-mine": (Chord("a", "toggle_agents", "The agents' work: list it, or count it"),),
    "show-project": (
        Chord("r", "show_tree('remaining')", "What is left"),
        Chord("a", "show_tree('all')", "Everything, done too"),
        Chord("y", "show_tree('yours')", "Open tasks that are yours"),
        Chord("g", "show_tree('agents')", "Open tasks that are the agent's"),
        Chord("b", "show_tree('blocked')", "Blocked, stuck or held"),
    ),
    "copy": (
        Chord("j", "copy_step('next')", "Next code block"),
        Chord("k", "copy_step('previous')", "Previous code block"),
        Chord("c", "copy_step('current')", "Current code block again"),
        Chord("h", "copy_block(1)", "Block under the mouse, whole"),
        Chord("1", "copy_block(1)", "Code block 1, and 2-9 likewise"),
        Chord("i", "copy_id", "Task id"),
        Chord("m", "copy_command", "Command"),
    ),
    "send": (
        Chord("j", "send_step('next')", "Next code block"),
        Chord("k", "send_step('previous')", "Previous code block"),
        Chord("c", "send_step('current')", "Current code block again"),
        Chord("h", "send_block(1)", "Block under the mouse, whole"),
        Chord("1", "send_block(1)", "Code block 1, and 2-9 likewise"),
    ),
    # One key per agent tool that works on a task; Claude Code is the first.
    "agent": (Chord("c", "launch('claude')", "Claude"),),
}

MENUS: dict[str, Menu] = {
    "go": Menu("g", Group.move, "Go to"),
    "sort": Menu("comma", Group.view, "Sort projects"),
    "show-projects": Menu("v", Group.view, "Show projects"),
    "show-mine": Menu("v", Group.view, "Show mine"),
    "show-project": Menu("v", Group.view, "Show the project's tasks"),
    "copy": Menu("c", Group.act, "Copy"),
    "send": Menu("s", Group.act, "Send to the shell pane"),
    "agent": Menu("A", Group.act, "Agent"),
}

_NAMES = {
    "space": "Space",
    "delete": "Del",
    "enter": "Enter",
    "escape": "Esc",
    "question_mark": "?",
    "full_stop": ".",
    "comma": ",",
    "greater_than_sign": ">",
    "less_than_sign": "<",
    "slash": "/",
    "left_square_bracket": "[",
    "right_square_bracket": "]",
    "home": "Home",
    "end": "End",
    "pageup": "PgUp",
    "pagedown": "PgDn",
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
}
_MODIFIERS = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt"}


def key_label(keys: str) -> str:
    """Return how a person writes Textual key name `keys`: `ctrl+u` is `Ctrl+U`.

    Args:
        keys: One Textual key name, such as `ctrl+u` or `question_mark`.

    Returns:
        The label to show.
    """
    *modifiers, last = keys.split("+")
    if last in _NAMES:
        base = _NAMES[last]
    elif len(last) > 1:
        base = last.upper() if last[0] == "f" and last[1:].isdigit() else last.title()
    else:
        base = last.upper() if modifiers else last
    names = [_MODIFIERS.get(part, part.title()) for part in modifiers]
    return "+".join([*names, base])


def footer_keys(tab: Tab) -> list[Key]:
    """Return the keys the footer shows on `tab`, in table order.

    Args:
        tab: The tab on top.

    Returns:
        Each key with a footer name whose tabs include `tab`.
    """
    return [key for key in KEYS if key.in_footer(tab)]


def help_rows() -> list[tuple[str, str, str]]:
    """Return every key and chord, grouped, for the help screen.

    Returns:
        Rows of group, key label and help, in group order; a chord reads `first second`.
    """
    rows: list[tuple[str, str, str]] = []
    for group in Group:
        for key in KEYS:
            if key.group is group:
                label = ", ".join(key_label(name) for name in key.keys.split(","))
                rows.append((group.value, label, key.help))
        for name, menu in MENUS.items():
            if menu.group is not group:
                continue
            for chord in CHORDS[name]:
                label = f"{key_label(menu.first)} {chord.key}"
                rows.append((group.value, label, f"{menu.title}: {chord.help}"))
    return rows


def _tabs_phrase(tabs: frozenset[Tab]) -> str:
    """Return `tabs` named in a sentence, in tab order: `the Projects, Mine and Unlock tabs`."""
    names = [TAB_NAMES[tab] for tab in Tab if tab in tabs]
    if len(names) == 1:
        return f"the {names[0]} tab"
    return f"the {', '.join(names[:-1])} and {names[-1]} tabs"


def tab_refusal(action: str, tab: Tab) -> str | None:
    """Return what a key says on `tab` when its action works only on other tabs.

    Args:
        action: The action a key runs, as `KEYS` declares it, without a namespace.
        tab: The tab in front.

    Returns:
        `KEY WHAT IT DOES: on the ... tab only`, such as `, sort: on the Projects tab only`; None
        when the action belongs on `tab`, or is no key's.
    """
    for key in KEYS:
        if key.action != action or tab in key.tabs:
            continue
        label = key_label(key.keys.split(",")[0])
        does = key.help[:1].lower() + key.help[1:]
        return f"{label} {does}: on {_tabs_phrase(key.tabs)} only"
    return None
