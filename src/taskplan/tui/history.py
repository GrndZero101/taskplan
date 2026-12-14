"""Where Escape goes back to: every tab the owner visited, and what it showed; no Textual.

The flow: `TpApp.go` pushes a `Step` for each move (a tab key, a project opened in tab 3, a target
opened in tab 4); `History.push` drops a step equal to the current one, so a key that changes
nothing adds nothing. Escape calls `History.back`, which drops the current step and returns the one
before it to restore, or None at the start, where Escape does nothing.
"""

from dataclasses import dataclass

from .keys import Tab


@dataclass(frozen=True)
class Step:
    """One place in the history: a tab, and the project or target it showed.

    `subject` is a project's name for `Tab.project`, a qualified id for `Tab.unlock`, and None for
    the other tabs, or for tab 3 or 4 before anything was opened in it.
    """

    tab: Tab
    subject: str | None = None


class History:
    """The steps visited, oldest first; the last one is where the owner is now."""

    def __init__(self, start: Step) -> None:
        """Start at `start`, which Escape never goes back past."""
        self.steps: list[Step] = [start]

    @property
    def current(self) -> Step:
        """The step the owner is on now."""
        return self.steps[-1]

    def push(self, step: Step) -> None:
        """Record a move to `step`, unless it is where the owner already is.

        Args:
            step: The tab and subject moved to.
        """
        if step != self.current:
            self.steps.append(step)

    def back(self) -> Step | None:
        """Drop the current step and return the one before it.

        Returns:
            The step to restore, or None when the current step is the first.
        """
        if len(self.steps) == 1:
            return None
        self.steps.pop()
        return self.current
