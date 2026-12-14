"""The line between a `tp ui` tab's list and its detail pane, which the owner drags to resize them.

The flow: a press on the `Divider` captures the mouse, so the drag keeps reaching it wherever the
pointer goes; each move while pressed posts `Divider.Dragged` with the pointer's place on the
screen, and the release lets the mouse go. `NavApp.divider_dragged` turns that place into the
pane's share (`ListScreen.share_at`) and sets the session's split, as `<` and `>` do.
"""

from textual import events
from textual.message import Message
from textual.widget import Widget


class Divider(Widget):
    """A one-cell line between the list and the detail pane, across or along the body."""

    class Dragged(Message):
        """The divider was dragged to column `x`, row `y` of the screen."""

        def __init__(self, x: int, y: int) -> None:
            """Carry the pointer's place on the screen."""
            super().__init__()
            self.x = x
            self.y = y

    def __init__(self) -> None:
        """Build the divider, not being dragged."""
        super().__init__(classes="divider")
        self.dragging = False

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """Start a drag: take the mouse until the button is let go.

        Args:
            event: The press.
        """
        event.stop()
        self.dragging = True
        self.capture_mouse()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        """While dragging, say where the pointer is.

        Args:
            event: The move.
        """
        if not self.dragging:
            return
        event.stop()
        self.post_message(self.Dragged(event.screen_x, event.screen_y))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        """End a drag and let the mouse go.

        Args:
            event: The release.
        """
        if not self.dragging:
            return
        event.stop()
        self.dragging = False
        self.release_mouse()
