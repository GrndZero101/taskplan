"""How the Projects tab orders and filters its rows, with no Textual and no snapshot.

The flow: the tab keeps a `Sort` and a `ProjectsShow`. A sort key (`,` then a letter) calls `pick`,
which flips the direction when the order is the one already in use and otherwise starts that order
afresh. `sort_label` and `show_label` word the order and the filter for the tab bar. `sort_names`
takes one `Figures` per project and returns their names in the order a `Sort` asks: by name, or by
a count, highest first, with ties in name order; `reverse` flips the count and leaves ties in name
order.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import NamedTuple


class Order(StrEnum):
    """What the Projects tab sorts by."""

    group = "group"
    by_name = "name"
    complete = "complete"
    yours = "yours"
    agents = "agents"
    blocked = "blocked"


class ProjectsShow(StrEnum):
    """Which projects the Projects tab lists."""

    tracked = "tracked"
    yours = "yours"
    all = "all"


@dataclass(frozen=True)
class Sort:
    """An order and its direction; `reverse` is the opposite of the order's own."""

    order: Order = Order.group
    reverse: bool = False


DEFAULT_SORT = Sort()


class Figures(NamedTuple):
    """The numbers a project is sorted on."""

    name: str
    percent: int | None
    yours: int
    agents: int
    blocked: int  # blocked, stuck and held


_LABELS = {
    Order.group: "by group",
    Order.by_name: "by name",
    Order.complete: "by % complete",
    Order.yours: "by work waiting on you",
    Order.agents: "by agent work ready",
    Order.blocked: "by blocked and held",
}


_SHOW_LABELS = {
    ProjectsShow.tracked: "tracked",
    ProjectsShow.yours: "yours",
    ProjectsShow.all: "all",
}


def show_label(show: ProjectsShow) -> str:
    """Return which projects the tab lists, in a word for the tab bar: `yours`.

    Args:
        show: The filter in use.

    Returns:
        The filter in a word.
    """
    return _SHOW_LABELS[show]


def pick(current: Sort, order: Order) -> Sort:
    """Return the sort a key asks for: the same order flips direction, another starts afresh.

    Args:
        current: The sort in use.
        order: The order the key names.

    Returns:
        `current` reversed when `order` is its order, else `Sort(order)`.
    """
    if order is current.order:
        return Sort(order, reverse=not current.reverse)
    return Sort(order)


def sort_label(sort: Sort) -> str:
    """Return the sort in words for the tab bar: `by % complete ↓`.

    Args:
        sort: The sort in use.

    Returns:
        The order, then an arrow: ↓ the order's own direction, ↑ reversed. By group has none until
        it is reversed.
    """
    label = _LABELS[sort.order]
    if sort.order is Order.group and not sort.reverse:
        return label
    return f"{label} {'↑' if sort.reverse else '↓'}"


def figure_of(order: Order, figures: Figures) -> int:
    """Return the number `order` sorts `figures` on; a project with no percent counts as -1.

    Args:
        order: The count order.
        figures: One project's figures.

    Returns:
        The figure.

    Raises:
        ValueError: When `order` sorts on no figure (group and name).
    """
    if order is Order.complete:
        return -1 if figures.percent is None else figures.percent
    if order is Order.yours:
        return figures.yours
    if order is Order.agents:
        return figures.agents
    if order is Order.blocked:
        return figures.blocked
    message = f"{order} has no figure to rank on; sort it by name instead"
    raise ValueError(message)


def _by_name(figures: Figures) -> str:
    """Return a project's name, the key of the name order."""
    return figures.name


def sort_names(figures: Sequence[Figures], sort: Sort) -> list[str]:
    """Return the projects' names in the order `sort` asks, for the orders that are not a group.

    Args:
        figures: One entry per project.
        sort: The order and direction.

    Returns:
        By name, A to Z; by a count, the most first, equal counts in name order. `reverse` flips
        the direction, and equal counts stay in name order.
    """
    named = sorted(figures, key=_by_name, reverse=sort.reverse and sort.order is Order.by_name)
    if sort.order in (Order.by_name, Order.group):
        return [item.name for item in named]
    ranked = sorted(named, key=partial(figure_of, sort.order), reverse=not sort.reverse)
    return [item.name for item in ranked]
