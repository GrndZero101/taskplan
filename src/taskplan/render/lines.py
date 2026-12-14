"""The lines `tp tree --lines` draws, so the tree looks like one: `├─`, `└─` and `│`.

`connectors_for` picks the set for the `Icons` in use: box drawing for `unicode`, the same with a
rounded last corner for `nerd`, and `|- `, `` `- `` and `|` for `ascii`. Every connector is three
characters wide, so whatever follows lines up as it does without them. `child_indents` gives each
of a node's children what goes before its first line (`head`) and before each line after it
(`body`): a branch and a stem for all but the last, the last corner and a gap for the last, or,
without lines, the plain indent the view already used.
"""

import dataclasses

from ..config import Icons


@dataclasses.dataclass(frozen=True)
class Connectors:
    """One set of tree lines: a branch, the last branch, a stem going on, and the gap after."""

    branch: str
    last: str
    stem: str
    gap: str


UNICODE_LINES = Connectors(branch="├─ ", last="└─ ", stem="│  ", gap="   ")
NERD_LINES = Connectors(branch="├─ ", last="╰─ ", stem="│  ", gap="   ")
ASCII_LINES = Connectors(branch="|- ", last="`- ", stem="|  ", gap="   ")


@dataclasses.dataclass(frozen=True)
class Indent:
    """What goes before a child's first line, and before each line after it."""

    head: str
    body: str


def connectors_for(icons: Icons) -> Connectors:
    """Return the tree lines for `icons`.

    Args:
        icons: The icon set in use.

    Returns:
        The ASCII, Nerd Font or Unicode connectors that match it.
    """
    if icons is Icons.ascii:
        return ASCII_LINES
    return NERD_LINES if icons is Icons.nerd else UNICODE_LINES


def child_indents(count: int, lines: Connectors | None, *, plain: Indent) -> list[Indent]:
    """Return an indent for each of `count` children: lines when given, else `plain` for each.

    Args:
        count: How many children there are.
        lines: The tree connectors, or `None` for no lines.
        plain: The indent to use for every child when there are no lines.

    Returns:
        One indent per child; the last one uses the closing connector.
    """
    if lines is None:
        return [plain] * count
    indents = [Indent(head=lines.branch, body=lines.stem)] * count
    if indents:
        indents[-1] = Indent(head=lines.last, body=lines.gap)
    return indents
