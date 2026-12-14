"""Progress as text: coloured bars, pie icons, and the lines `tp status` and `tp tree` open with.

A percent's look comes from two functions every view shares. `percent_style` colours it on a
scale from red at 0 through amber at 50 to green at 99 (`_blend`), with 100 bold bright green and
no work dim; rich lowers the colour to what the terminal can show, and drops it for a pipe or
`NO_COLOR`. `pie` picks its icon for the `Icons` in use (`glyphs_for`: the `icons` setting, or
ASCII where the terminal's encoding cannot hold the glyphs): a pie filling with the percent.

`percent_badge` puts the two together, `◑ 42%`; `coloured_bar` draws the eight-cell bar (`bar`)
in the percent's colour. `progress_line` is `tp status`'s first line and `project_line` `tp tree`'s,
built from those. See docs/spec-progress.md.
"""

from rich.color import Color
from rich.style import Style
from rich.text import Text

from ..config import Icons
from ..progress import Figure, Progress, percent_of

BAR_CELLS = 8
# A glyph the bar and the tree need; an encoding that cannot hold it gets the ASCII forms.
PROBE = "✓"
FULL = "█"
EMPTY = "░"
ASCII_FULL = "#"
ASCII_EMPTY = "-"

# The scale's three anchors, as red, green and blue.
RED = (215, 58, 58)
AMBER = (232, 170, 40)
GREEN = (64, 182, 84)
HALF = 50
DONE_PERCENT = 100
LAST_BEFORE_DONE = 99
DONE_STYLE = Style(color="bright_green", bold=True)
NO_WORK_STYLE = Style(dim=True)

# Pies by how full: unicode has five, a Nerd Font an outline, seven slices and a check.
UNICODE_PIES = ("○", "◔", "◑", "◕", "●")
NERD_EMPTY = "\U000f0766"  # md-circle_outline
NERD_SLICES = tuple(chr(code) for code in range(0xF0A9E, 0xF0AA5))  # md-circle_slice_1 to _7
NERD_DONE = "\U000f05e0"  # md-check_circle


def ascii_only(encoding: str | None) -> bool:
    """Return True when text in `encoding` cannot hold the bar's and the tree's glyphs.

    Args:
        encoding: The output's encoding name, or None when unknown (treated as ASCII).

    Returns:
        True when the glyph probe cannot be encoded, or the encoding is not known to Python.
    """
    try:
        PROBE.encode(encoding or "ascii")
    except UnicodeEncodeError, LookupError:
        return True
    return False


def glyphs_for(icons: Icons, encoding: str | None) -> Icons:
    """Return the icons to draw with: the setting, or ASCII where the encoding needs it.

    Args:
        icons: The icon set the settings ask for.
        encoding: The output's encoding name, or None when unknown.

    Returns:
        `icons`, or `Icons.ascii` when `encoding` cannot hold the glyphs.
    """
    return Icons.ascii if ascii_only(encoding) else icons


def _mix(start: tuple[int, int, int], end: tuple[int, int, int], share: float) -> Color:
    """Return the colour `share` of the way from `start` to `end`."""
    red, green, blue = (round(a + (b - a) * share) for a, b in zip(start, end, strict=True))
    return Color.from_rgb(red, green, blue)


def _blend(percent: int) -> Color:
    """Return the scale's colour for a percent below 100: red, to amber at 50, to green at 99."""
    if percent <= HALF:
        return _mix(RED, AMBER, percent / HALF)
    return _mix(AMBER, GREEN, (percent - HALF) / (LAST_BEFORE_DONE - HALF))


def percent_style(percent: int | None) -> Style:
    """Return a percent's style: dim with no work, bold bright green at 100, else its colour.

    Args:
        percent: The percent done, or None when there is no work.

    Returns:
        The rich style to draw the percent in.
    """
    if percent is None:
        return NO_WORK_STYLE
    if percent >= DONE_PERCENT:
        return DONE_STYLE
    return Style(color=_blend(percent))


def _nerd_pie(percent: int) -> str:
    """Return the Nerd Font pie: an outline at 0, a slice in between, a check at 100."""
    if percent <= 0:
        return NERD_EMPTY
    if percent >= DONE_PERCENT:
        return NERD_DONE
    return NERD_SLICES[min(len(NERD_SLICES) - 1, percent * len(NERD_SLICES) // DONE_PERCENT)]


def _unicode_pie(percent: int) -> str:
    """Return the Unicode pie: empty at 0, a quarter, half or three quarters, full at 100."""
    if percent <= 0:
        return UNICODE_PIES[0]
    if percent >= DONE_PERCENT:
        return UNICODE_PIES[-1]
    partial = len(UNICODE_PIES) - 2
    return UNICODE_PIES[1 + min(partial - 1, percent * partial // DONE_PERCENT)]


def pie(percent: int | None, icons: Icons) -> str:
    """Return the pie icon for `percent` in `icons`; none in ASCII, or with no work.

    Args:
        percent: The percent done, or None when there is no work.
        icons: The icon set to draw from.

    Returns:
        The pie glyph, or an empty string in ASCII or with no work.
    """
    if percent is None or icons is Icons.ascii:
        return ""
    return _nerd_pie(percent) if icons is Icons.nerd else _unicode_pie(percent)


def percent_text(percent: int | None) -> str:
    """Return `14%`, or `-` when there is no work to take a percent of.

    Args:
        percent: The percent done, or None when there is no work.

    Returns:
        The percent as text.
    """
    return "-" if percent is None else f"{percent}%"


def percent_badge(percent: int | None, icons: Icons, *, width: int = 0) -> Text:
    """Return the pie and the percent, `◑ 42%`, in the percent's colour; `-` with no work.

    `width` right-justifies the percent, so badges in a column keep their pies in line.

    Args:
        percent: The percent done, or None when there is no work.
        icons: The icon set to draw from.
        width: The width to right-justify the percent to; 0 leaves it as is.

    Returns:
        The styled pie and percent.
    """
    icon = pie(percent, icons)
    words = percent_text(percent).rjust(width)
    return Text(f"{icon} {words}" if icon else words, style=percent_style(percent))


def bar(
    done: int, total: int, *, full: str = FULL, empty: str = EMPTY, cells: int = BAR_CELLS
) -> str:
    """Return a bar of `cells` cells, filled in proportion to `done` out of `total`.

    Args:
        done: How many are done.
        total: How many there are; 0 gives an empty bar.
        full: The character for a filled cell.
        empty: The character for an unfilled cell.
        cells: How many cells wide; `BAR_CELLS` unless a view draws a longer bar.

    Returns:
        The bar as a string.
    """
    filled = round(cells * done / total) if total else 0
    return full * filled + empty * (cells - filled)


def coloured_bar(figure: Figure, icons: Icons) -> Text:
    """Return the bar in the percent's colour; `#` and `-` in ASCII.

    Args:
        figure: The done and total counts to draw.
        icons: The icon set; `Icons.ascii` picks the ASCII cells.

    Returns:
        The coloured bar.
    """
    if icons is Icons.ascii:
        drawn = bar(figure.done, figure.total, full=ASCII_FULL, empty=ASCII_EMPTY)
    else:
        drawn = bar(figure.done, figure.total)
    return Text(drawn, style=percent_style(figure.percent))


def _joined(parts: list[Text | str]) -> Text:
    """Return `parts` joined with ` · `, each keeping its own style."""
    pieces = [Text(part) if isinstance(part, str) else part for part in parts]
    return Text(" · ").join(pieces)


def _milestones_part(progress: Progress) -> list[Text | str]:
    """Return `["3 of 7 milestones"]`, or nothing for a project without milestones."""
    count = progress.milestones
    return [f"{count.done} of {count.total} milestones"] if count.total else []


def project_line(name: str, progress: Progress, icons: Icons) -> Text:
    """Return `tp tree`'s first line: the project, its bar, percent, done of total, left, focus.

    Args:
        name: The project's name.
        progress: The project's progress figures.
        icons: The icon set to draw from.

    Returns:
        The styled line.
    """
    figure = progress.overall
    head = Text.assemble(coloured_bar(figure, icons), " ", percent_badge(figure.percent, icons))
    parts: list[Text | str] = [
        head,
        f"{progress.done} of {progress.total}",
        f"{progress.left} left",
        *_milestones_part(progress),
    ]
    if progress.focus is not None:
        parts.append(Text.assemble("focus ", percent_badge(progress.focus.percent, icons)))
    return Text.assemble(Text(name, style="bold"), "  ", _joined(parts))


def progress_line(progress: Progress, icons: Icons) -> Text:
    """Return the summary line: percent, done of total, what is left, milestones, the focus.

    Args:
        progress: The project's progress figures.
        icons: The icon set to draw from.

    Returns:
        The styled line, or `no work yet` when there is no work.
    """
    if not progress.total:
        return Text("no work yet", style=NO_WORK_STYLE)
    parts: list[Text | str] = [
        Text.assemble(percent_badge(progress.percent, icons), " done"),
        f"{progress.done} of {progress.total}",
        f"{progress.left} left",
        *_milestones_part(progress),
    ]
    focus = progress.focus
    if focus is not None:
        milestones = ", ".join(focus.milestones)
        detail = f" ({focus.done} of {focus.total}, {milestones})"
        parts.append(Text.assemble("focus ", percent_badge(focus.percent, icons), detail))
    return _joined(parts)


def milestone_percent(progress: Progress) -> int | None:
    """Return the milestones done as a floored percent of those counted; None without any.

    Args:
        progress: The project's progress figures.

    Returns:
        The percent of milestones done, or None when none are counted.
    """
    return percent_of(progress.milestones.done, progress.milestones.total)
