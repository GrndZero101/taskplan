"""The TUI's action keys and the requests they build, and each screen's CLI command; no Textual.

The parity test reads `ACTION_KEYS`: every request type here must render a `tp` command the real
CLI parses, so a key can never do what the CLI cannot. Keys that act on nothing in a store —
copy, reload, opening a project, help, quit — are not here. It reads `SCREEN_COMMANDS` too: every
`ListScreen` in `tui` names the `tp` command whose data it shows, and that command must parse.
"""

from ..actions import (
    AddNote,
    Answer,
    Approve,
    Decide,
    Done,
    FixDependency,
    Focus,
    Open,
    SetPriority,
    Unblock,
    Unfocus,
)

ACTION_KEYS: dict[str, tuple[type, ...]] = {
    "a": (Approve,),
    "d": (Done,),
    "n": (Answer, Decide),
    "N": (AddNote,),
    "u": (Unblock,),
    "f": (Focus, Unfocus),
    "p": (SetPriority,),
    "x": (FixDependency,),
    "t": (Open,),
    "o": (Open,),
    "A": (Open,),
}

# Each screen, by class name, and a sample of the `tp` command whose data it shows.
SCREEN_COMMANDS: dict[str, list[str]] = {
    "ProjectsScreen": ["status", "--all-projects"],
    "MineScreen": ["mine", "--all-projects"],
    "ProjectScreen": ["tree"],
    "UnlockScreen": ["unlock", "p:T-0001"],
    "DecisionsScreen": ["decisions", "--all-projects"],
}
