"""Fitting a brief's included texts into a character budget, the same way every time.

`fit` takes the texts in the order the brief shows them. While their total length is over the
budget it cuts the longest text not yet cut (the first of equals), at a line boundary, by as much
as is still over, and puts a marker in place of what it removed: `[cut: N characters; read
PATH#anchor]`. The same input gives the same output, so a brief is stable for a given store.
"""

import dataclasses
from collections.abc import Sequence


@dataclasses.dataclass(frozen=True)
class Fitted:
    """A text after fitting, and how many characters were cut from it."""

    text: str
    cut_chars: int = 0


def cut_marker(removed: int, where: str) -> str:
    """Return the marker that replaces `removed` characters, naming where to read them.

    Args:
        removed: How many characters were cut.
        where: Where the full text can be read.

    Returns:
        The marker line, ending in a newline.
    """
    return f"[cut: {removed} characters; read {where}]\n"


def _keep_lines(text: str, keep: int) -> str:
    """Return the whole lines at the start of `text` that fit in `keep` characters."""
    end = text.rfind("\n", 0, keep)
    return text[: end + 1] if end >= 0 else ""


def _longest(texts: Sequence[str], skip: set[int]) -> int | None:
    """Return the index of the longest non-empty text not in `skip`, the first of equals."""
    best: int | None = None
    for index, text in enumerate(texts):
        if index in skip or not text:
            continue
        if best is None or len(text) > len(texts[best]):
            best = index
    return best


def fit(texts: Sequence[str], where: Sequence[str], max_chars: int) -> list[Fitted]:
    """Return `texts` cut to fit `max_chars` in total; `where` names each text's source.

    Args:
        texts: The texts to fit, in order.
        where: Where each text can be read in full, one per text.
        max_chars: The total character budget for all the texts.

    Returns:
        One `Fitted` per text, the longest cut first, each cut ending in a marker.
    """
    current = list(texts)
    removed = [0] * len(current)
    total = sum(len(text) for text in current)
    cut: set[int] = set()
    while total > max_chars:
        index = _longest(current, cut)
        if index is None:
            break
        text = current[index]
        kept = _keep_lines(text, max(0, len(text) - (total - max_chars)))
        removed[index] = len(text) - len(kept)
        total -= removed[index]
        current[index] = kept + cut_marker(removed[index], where[index])
        cut.add(index)
    return [
        Fitted(text=text, cut_chars=count) for text, count in zip(current, removed, strict=True)
    ]
