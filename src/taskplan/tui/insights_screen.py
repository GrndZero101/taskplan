"""The insights panel of `tp ui`: `i` opens it over any tab, as Help opens over it.

`InsightsScreen` lays out an `insights.Insights` section by section, in the words of
`insights_text`: the bars, this week, where the owner is the bottleneck, the items to do first,
what is stuck, and the groups; a section with nothing in it is left out. "Do these first" is a list: Enter on an item
closes the panel with that item's id, which `TpApp` opens Mine on. `i`, Escape and `q` close it
with nothing chosen.
"""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from .insights import Insights
from .insights_text import (
    bottleneck_line,
    first_label,
    group_line,
    heading,
    measure_line,
    stuck_line,
    week_line,
)
from .once_modal import OnceModal

HINT = "Enter: open in Mine · i or Esc: close"


def _measures(insights: Insights) -> list[Widget]:
    """Return the bars, one line each."""
    lines = [measure_line(measure) for measure in insights.measures]
    return [Static(line, markup=False) for line in lines]


def _bottlenecks(insights: Insights) -> list[Widget]:
    """Return the bottleneck section, or nothing when the owner holds no work."""
    if not insights.bottlenecks:
        return []
    most = insights.bottlenecks[0].behind
    lines = [bottleneck_line(item, most) for item in insights.bottlenecks]
    return [Static(heading("Where you're the bottleneck")), *(Static(line) for line in lines)]


def _week(insights: Insights) -> list[Widget]:
    """Return what this week closed and added, or nothing for a quiet week."""
    if insights.week is None:
        return []
    return [Static(heading("This week")), Static(week_line(insights.week))]


def _stuck(insights: Insights) -> list[Widget]:
    """Return the stuck section, or nothing when no task has stood still too long."""
    if not insights.stuck:
        return []
    return [Static(heading("Stuck")), *(Static(stuck_line(item)) for item in insights.stuck)]


def _groups(insights: Insights) -> list[Widget]:
    """Return the groups section, or nothing when there is no group to show."""
    if not insights.groups:
        return []
    return [Static(heading("Groups")), *(Static(group_line(group)) for group in insights.groups)]


class InsightsScreen(OnceModal[str | None]):
    """The insights panel; dismissed with the id of an item to open in Mine, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape,i,q", "close", "Close")]

    def __init__(self, insights: Insights) -> None:
        """Show `insights`."""
        super().__init__()
        self.insights = insights
        options = [Option(first_label(item), id=item.id) for item in insights.first]
        self.first = OptionList(*options, id="insights-first", markup=False)

    def compose(self) -> ComposeResult:
        """Lay out each section that has something to show, then the hint.

        Yields:
            The dialog holding the sections.
        """
        insights = self.insights
        parts: list[Widget] = [*_measures(insights), *_week(insights), *_bottlenecks(insights)]
        if insights.first:
            parts += [Static(heading("Do these first")), self.first]
        parts += [*_stuck(insights), *_groups(insights), Static(HINT, classes="hint")]
        dialog = Vertical(*parts, classes="dialog", id="insights-dialog")
        dialog.border_title = f"Insights · {self.insights.label}"
        yield dialog

    def on_mount(self) -> None:
        """Focus the items to do first, so Enter opens one, leaving the panel at its top."""
        if self.insights.first:
            self.first.focus(scroll_visible=False)
        # The list scrolls its highlight into view as it mounts; the panel opens at its bars.
        dialog = self.query_one("#insights-dialog", Vertical)
        self.call_after_refresh(dialog.scroll_home, animate=False)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Close with the chosen item's id.

        Args:
            event: The selection, carrying the option whose id is the item's.
        """
        self.finish(event.option.id)

    def action_close(self) -> None:
        """Close with nothing chosen."""
        self.finish(None)
