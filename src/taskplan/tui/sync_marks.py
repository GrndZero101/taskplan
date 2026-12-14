"""The Projects tab's sync markers, with no Textual: where each project stood at the last `S`.

The flow: `S` runs `project_sync.sync_projects` off the screen's thread, and the app keeps the
rows by project name. `with_sync` puts each project's markers into the Sync cell of its overview
row (`sync_cell`), as chips: `↑N` ahead, `↓N` behind, `dirty`, `in step`, or what kept the fetch
from saying (`no upstream`, `fetch failed`, `skipped`). Each chip's colour comes from the theme
(`palette_from`), on the same surface as the action row's key chips; the word is always in the
chip, so colour is never the only signal. `sync_line` is the detail pane's line for one project,
and `sync_note` the note said when a sync finishes.
"""

import dataclasses
import re
from collections.abc import Mapping

from rich.text import Text

from ..project_sync import ProjectSync
from .rows import Row

SYNC_COLUMN = "Sync"
NOT_SYNCED = "Sync: not fetched yet; S fetches every project"
IN_STEP = "in step"
DIRTY = "dirty"
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_GAP = " "
_WORDS = {"no-upstream": "no upstream", "failed": "fetch failed", "skipped": "skipped"}


@dataclasses.dataclass(frozen=True)
class SyncPalette:
    """The styles of the sync chips; the app's come from its theme."""

    ahead: str = "cyan"
    behind: str = "yellow"
    dirty: str = "magenta"
    current: str = "green"
    failed: str = "red"
    other: str = "dim"
    chip: str = ""  # the chips' background, as a style suffix such as ` on #313244`


DEFAULT_SYNC_PALETTE = SyncPalette()

# Each colour field and the theme variable it takes its colour from.
_THEME_NAMES = {
    "ahead": "text-primary",
    "behind": "text-warning",
    "dirty": "text-secondary",
    "current": "text-success",
    "failed": "text-error",
}


def _colour(variables: Mapping[str, str], name: str, default: str) -> str:
    """Return the theme's colour for variable `name`, or `default` when it has no `#rrggbb` one."""
    value = variables.get(name, "")
    return value if _HEX.fullmatch(value) else default


def palette_from(variables: Mapping[str, str]) -> SyncPalette:
    """Return the sync palette of a theme: each colour from its variable, else the default's.

    Args:
        variables: The theme's variables, such as Textual's `App.theme_variables`.

    Returns:
        The palette; the chips sit on `surface-lighten-1` when the theme has it.
    """
    default = DEFAULT_SYNC_PALETTE
    surface = _colour(variables, "surface-lighten-1", "")
    return SyncPalette(
        ahead=_colour(variables, _THEME_NAMES["ahead"], default.ahead),
        behind=_colour(variables, _THEME_NAMES["behind"], default.behind),
        dirty=_colour(variables, _THEME_NAMES["dirty"], default.dirty),
        current=_colour(variables, _THEME_NAMES["current"], default.current),
        failed=_colour(variables, _THEME_NAMES["failed"], default.failed),
        chip=f" on {surface}" if surface else "",
    )


def _marks(row: ProjectSync, palette: SyncPalette) -> list[tuple[str, str]]:
    """Return each marker of `row` with its colour, in the order the cell shows them."""
    if row.outcome != "ok":
        colour = palette.failed if row.outcome == "failed" else palette.other
        return [(_WORDS[row.outcome], colour)]
    marks: list[tuple[str, str]] = []
    if row.ahead:
        marks.append((f"↑{row.ahead}", palette.ahead))
    if row.behind:
        marks.append((f"↓{row.behind}", palette.behind))
    if row.dirty:
        marks.append((DIRTY, palette.dirty))
    return marks or [(IN_STEP, palette.current)]


def sync_cell(row: ProjectSync | None, palette: SyncPalette = DEFAULT_SYNC_PALETTE) -> Text:
    """Return the Sync cell of a project: a chip per marker, or nothing before a sync.

    Args:
        row: Where the project stood at the last sync, or None when it has not been synced.
        palette: The chips' colours.

    Returns:
        Such as ` ↑1 ` then ` dirty `, each in its colour on the chip surface.
    """
    cell = Text()
    if row is None:
        return cell
    for at, (word, colour) in enumerate(_marks(row, palette)):
        if at:
            cell.append(_GAP)
        cell.append(f" {word} ", style=f"bold {colour}{palette.chip}")
    return cell


def with_sync(
    rows: list[Row],
    synced: Mapping[str, ProjectSync],
    column: int,
    palette: SyncPalette = DEFAULT_SYNC_PALETTE,
) -> list[Row]:
    """Return `rows` with the Sync cell of each synced project's row filled in.

    Args:
        rows: The overview's rows; a readable project's row is keyed by its name.
        synced: The last sync's rows, by project name.
        column: The Sync cell's place in a row.
        palette: The chips' colours.

    Returns:
        The rows, a project the last sync reached carrying its markers; any other row as it was.
    """
    filled: list[Row] = []
    for row in rows:
        found = synced.get(row.key)
        if found is None:
            filled.append(row)
            continue
        cells = (*row.cells[:column], sync_cell(found, palette), *row.cells[column + 1 :])
        filled.append(row._replace(cells=cells))
    return filled


def sync_line(row: ProjectSync | None) -> str:
    """Return the detail pane's line on where a project stood at the last sync.

    Args:
        row: The project's last sync, or None when it has not been synced.

    Returns:
        Such as `Sync: main → origin/main · ↑1 dirty`, or why the fetch could not say.
    """
    if row is None:
        return NOT_SYNCED
    words = " ".join(word for word, _ in _marks(row, DEFAULT_SYNC_PALETTE))
    if row.outcome != "ok":
        return f"Sync: {words}: {row.reason}" if row.reason else f"Sync: {words}"
    return f"Sync: {row.branch} → {row.upstream} · {words}"


def sync_note(rows: list[ProjectSync]) -> str:
    """Return the note said when a sync finishes: how many were fetched, behind and failed.

    Args:
        rows: The sync's rows.

    Returns:
        Such as `fetched 3 projects · 1 behind · 1 failed: web`.
    """
    parts = [f"fetched {len(rows)} project{'' if len(rows) == 1 else 's'}"]
    behind = [row.name for row in rows if row.behind]
    if behind:
        parts.append(f"{len(behind)} behind")
    failed = [row.name for row in rows if row.outcome == "failed"]
    if failed:
        parts.append(f"{len(failed)} failed: {', '.join(failed)}")
    return " · ".join(parts)
