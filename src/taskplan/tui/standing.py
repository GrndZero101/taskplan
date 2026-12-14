"""How each project on the Projects tab stands, at a glance: one state, its glyph and colour.

The flow: `overview._project_entry` asks `standing_of` for a readable project's state from its
figures, the same counts its row shows: yours when anything waits on the owner; else moving when
agents have work ready or in hand; else stuck when work is left, since none of it can move (it is
blocked, stuck, held, or waits on those); else done. Red thus means a project cannot move, not
merely that some of it is blocked. `ORDER` lists the states worst first. The row's
name carries the state's glyph (`GLYPHS`), so it reads without colour, and the name and Done cells
take its style from a `StandingPalette`, which the screen fills from the theme (`palette_from`).
A group's heading takes the worst of its projects' states (`worst`). `legend` is the line the `?`
help shows.
"""

import dataclasses
import re
from collections.abc import Iterable, Mapping
from enum import StrEnum

from rich.text import Text

from ..progress import Progress
from .sorting import Figures


class Standing(StrEnum):
    """Where a project stands, worst first: nothing can move, you, agents, nothing open."""

    stuck = "stuck"
    yours = "yours"
    moving = "moving"
    done = "done"


ORDER = (Standing.stuck, Standing.yours, Standing.moving, Standing.done)

GLYPHS = {
    Standing.stuck: "✖",
    Standing.yours: "◆",
    Standing.moving: "●",
    Standing.done: "✓",
}

_WORDS = {
    Standing.stuck: "stuck: nothing can move",
    Standing.yours: "waits on you",
    Standing.moving: "agents at work",
    Standing.done: "nothing open",
}

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


@dataclasses.dataclass(frozen=True)
class StandingPalette:
    """The style each state takes; the app's come from its theme."""

    stuck: str = "red"
    yours: str = "yellow"
    moving: str = "green"
    done: str = "dim"

    def style(self, standing: Standing) -> str:
        """Return the style of `standing`.

        Args:
            standing: The project's state.

        Returns:
            Its colour, or `dim` for done.
        """
        styles = {
            Standing.stuck: self.stuck,
            Standing.yours: self.yours,
            Standing.moving: self.moving,
            Standing.done: self.done,
        }
        return styles[standing]


DEFAULT_STANDING_PALETTE = StandingPalette()

# Each coloured state and the theme variable it takes its colour from; done stays dim.
_THEME_NAMES = {
    Standing.stuck: "text-error",
    Standing.yours: "text-warning",
    Standing.moving: "text-success",
}


def palette_from(variables: Mapping[str, str]) -> StandingPalette:
    """Return the palette of a theme: each colour from its variable, else the default's.

    Args:
        variables: The theme's variables, such as Textual's `App.theme_variables`.

    Returns:
        The palette; a variable that is missing or no `#rrggbb` colour keeps the default.
    """
    default = DEFAULT_STANDING_PALETTE
    return StandingPalette(
        stuck=_colour(variables, Standing.stuck, default.stuck),
        yours=_colour(variables, Standing.yours, default.yours),
        moving=_colour(variables, Standing.moving, default.moving),
    )


def _colour(variables: Mapping[str, str], standing: Standing, default: str) -> str:
    """Return the colour the theme gives `standing`, or `default`."""
    value = variables.get(_THEME_NAMES[standing], "")
    return value if _HEX.fullmatch(value) else default


def standing_of(figures: Figures, progress: Progress) -> Standing:
    """Return where a readable project stands: who, if anyone, can move it now.

    Blocked work alone does not make a project stuck while the owner or an agent can still move
    some of it; the Blocked and Held columns count that work either way.

    Args:
        figures: The project's counts, as its row shows them.
        progress: The project's progress, for the work left.

    Returns:
        Stuck, yours, moving or done.
    """
    if figures.yours:
        return Standing.yours
    if figures.agents:
        return Standing.moving
    if progress.left:
        return Standing.stuck  # work is left, and neither the owner nor an agent can take it
    return Standing.done


def worst(standings: Iterable[Standing]) -> Standing | None:
    """Return the worst of `standings`, by `ORDER`.

    Args:
        standings: The states of a group's projects.

    Returns:
        The first of them in `ORDER`, or None when there are none.
    """
    found = set(standings)
    return next((standing for standing in ORDER if standing in found), None)


def marked(name: str, standing: Standing, palette: StandingPalette) -> Text:
    """Return a project's name with its state's glyph before it, in its state's style.

    Args:
        name: The project's name.
        standing: Its state.
        palette: The styles.

    Returns:
        Such as `✖ api`, styled.
    """
    return Text(f"{GLYPHS[standing]} {name}", style=palette.style(standing))


def legend(palette: StandingPalette = DEFAULT_STANDING_PALETTE) -> Text:
    """Return the line the `?` help shows: each state's glyph and words, in its style.

    Args:
        palette: The styles.

    Returns:
        One line naming the four states, worst first.
    """
    line = Text("Projects: ")
    for place, standing in enumerate(ORDER):
        if place:
            line.append(" · ")
        line.append(f"{GLYPHS[standing]} {_WORDS[standing]}", style=palette.style(standing))
    return line
