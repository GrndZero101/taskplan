"""How `tp ui` divides a tab between its list and its detail pane, as the owner sets it.

The flow: the app keeps one `Split` for the session. `<` and `>` (`NavApp.action_narrow_detail`,
`action_widen_detail`) replace it with `narrowed` or `widened`, starting from the share the pane
has now (`share_of`) while the owner has not set one; `z` replaces it with `toggled_zoom`, and
dragging the divider with `dragged_to`, the share under the pointer (`share_at`). Each
tab's `ListScreen.lay_out` then applies it: `fractions` gives the list's and the pane's `fr`
weights, along the width beside each other or along the height when stacked; None leaves the
stylesheet's own split.
"""

from dataclasses import dataclass, replace

STEP = 10  # percent of the body each < or > moves the divider
MIN_SHARE = 20
MAX_SHARE = 80


@dataclass(frozen=True)
class Split:
    """The detail pane's share of the body in percent, None for the stylesheet's; and zoom."""

    share: int | None = None
    zoomed: bool = False


def share_of(detail: int, body: int) -> int:
    """Return the pane's share of the body now, in percent, rounded to a step and within bounds.

    Args:
        detail: The pane's length along the split, in cells.
        body: The body's length along the split, in cells.

    Returns:
        The share, a multiple of `STEP` between `MIN_SHARE` and `MAX_SHARE`.
    """
    if body <= 0:
        return MIN_SHARE
    share = round(detail * 100 / body / STEP) * STEP
    return min(MAX_SHARE, max(MIN_SHARE, share))


def widened(split: Split, current: int) -> Split:
    """Return `split` with the pane one step wider, out of zoom.

    Args:
        split: The split now.
        current: The pane's share now, used while `split` has none of its own.

    Returns:
        The new split, its share at most `MAX_SHARE`.
    """
    start = split.share if split.share is not None else current
    return Split(min(MAX_SHARE, start + STEP), zoomed=False)


def narrowed(split: Split, current: int) -> Split:
    """Return `split` with the pane one step narrower, out of zoom.

    Args:
        split: The split now.
        current: The pane's share now, used while `split` has none of its own.

    Returns:
        The new split, its share at least `MIN_SHARE`.
    """
    start = split.share if split.share is not None else current
    return Split(max(MIN_SHARE, start - STEP), zoomed=False)


def toggled_zoom(split: Split) -> Split:
    """Return `split` with the pane zoomed to the whole body, or back from it.

    Args:
        split: The split now.

    Returns:
        The new split, its share kept for when zoom ends.
    """
    return replace(split, zoomed=not split.zoomed)


def fractions(split: Split) -> tuple[int, int] | None:
    """Return the list's and the pane's `fr` weights, or None for the stylesheet's split.

    Args:
        split: The split to apply.

    Returns:
        The two weights, the list's 0 when zoomed (it is then hidden); None with no share set.
    """
    if split.zoomed:
        return (0, 1)
    if split.share is None:
        return None
    return (100 - split.share, split.share)


def share_at(pointer: int, start: int, length: int) -> int:
    """Return the pane's share, in percent, with the divider under `pointer`, within bounds.

    The pane runs from the divider to the body's far end, so its share is what lies past the
    pointer.

    Args:
        pointer: The pointer's column, or its row when stacked, on the screen.
        start: The body's first column, or first row, on the screen.
        length: The body's width, or height.

    Returns:
        The share, between `MIN_SHARE` and `MAX_SHARE`.
    """
    if length <= 0:
        return MIN_SHARE
    share = round((start + length - pointer) * 100 / length)
    return min(MAX_SHARE, max(MIN_SHARE, share))


def dragged_to(share: int) -> Split:
    """Return the split the divider dragged to `share` gives: that share, out of zoom.

    Args:
        share: The pane's share under the pointer, in percent.

    Returns:
        The new split.
    """
    return Split(share, zoomed=False)
