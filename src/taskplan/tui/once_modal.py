"""A modal screen that closes once, however fast the keys that close it arrive.

Keys typed quickly can reach a dialog after one of them has closed it but before Textual has
taken it off the screen stack. A second `dismiss` then pops the screen beneath, the tab itself,
and Textual stops the app. Every dialog of `tp ui` closes through `OnceModal.finish`, which
dismisses only the first time and ignores the rest.
"""

from textual.screen import ModalScreen


class OnceModal[ResultT](ModalScreen[ResultT]):
    """A modal screen whose `finish` dismisses it once; later calls do nothing."""

    def __init__(self) -> None:
        """Start open."""
        super().__init__()
        self.finished = False

    def finish(self, result: ResultT) -> None:
        """Dismiss with `result`, the first time only.

        Args:
            result: What the dialog hands back to the code that opened it.
        """
        if self.finished:
            return
        self.finished = True
        self.dismiss(result)
