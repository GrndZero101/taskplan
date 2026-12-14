"""Click targets drawn in their own colours: a line of content and where on it each click goes.

Textual's `@click` markup paints every link in the widget's link colour, over the colours of the
text it covers, so a pill or a key chip would lose its accent. `ClickableStatic` instead shows a
`Clickable`, the content plus a `ClickTarget` per clickable stretch, and on a click runs the action
of the target under the mouse (`target_at`).
"""

from dataclasses import dataclass

from textual import events
from textual.content import Content
from textual.widgets import Static


@dataclass(frozen=True)
class ClickTarget:
    """A stretch of one line, `start` to `end` in cells, and the app action a click on it runs."""

    line: int
    start: int
    end: int
    action: str


@dataclass(frozen=True)
class Clickable:
    """Content to show, and the stretches of it a click acts on."""

    content: Content
    targets: tuple[ClickTarget, ...] = ()


def target_at(targets: tuple[ClickTarget, ...], x: int, y: int) -> str | None:
    """Return the action of the target at column `x` of line `y`, or None where there is none.

    Args:
        targets: The click targets.
        x: The column, in cells from the left.
        y: The line, from the top.

    Returns:
        The action to run.
    """
    for target in targets:
        if target.line == y and target.start <= x < target.end:
            return target.action
    return None


class ClickableStatic(Static):
    """A `Static` showing a `Clickable`, which runs the action of whatever stretch is clicked."""

    def __init__(self, *, classes: str = "") -> None:
        """Start empty.

        Args:
            classes: The widget's CSS classes.
        """
        super().__init__(classes=classes, markup=False)
        self.targets: tuple[ClickTarget, ...] = ()

    def show(self, clickable: Clickable) -> None:
        """Show `clickable`'s content, and act on clicks on its targets.

        Args:
            clickable: What to show.
        """
        self.targets = clickable.targets
        self.update(clickable.content)

    async def on_click(self, event: events.Click) -> None:
        """Run the action of the target under the mouse, if any.

        Args:
            event: The click.
        """
        offset = event.get_content_offset(self)
        if offset is None:
            return
        action = target_at(self.targets, offset.x, offset.y)
        if action is None:
            return
        event.stop()
        await self.app.run_action(action)
