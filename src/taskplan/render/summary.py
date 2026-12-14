"""The words of the summary across projects: each count with its percent, and what is the owner's.

`summary_parts` is what the Projects tab's summary strip and the line under
`tp status --all-projects` both say after their own figures, so the two cannot drift apart: the
tasks and the checkpoints, each `counted` as `done/total (percent%)`, then `owner_part`, the
owner's items to act on now and the open work they hold back. A project's detail pane says
`owner_part` alone. Percents are floored, as everywhere in tp (`progress.percent_of`).
"""

from ..progress import Count, Totals, percent_of


def counted(name: str, count: Count) -> str:
    """Return `Tasks 342/590 (57%)`; a count of nothing has no percent.

    Args:
        name: What is counted.
        count: How many are done out of how many.

    Returns:
        The count in words.
    """
    words = f"{name} {count.done}/{count.total}"
    percent = percent_of(count.done, count.total)
    return words if percent is None else f"{words} ({percent}%)"


def owner_part(*, yours: int, behind: int, left: int) -> str:
    """Return what is the owner's: `Yours 30 now · holding 17 of 260 left (6%)`.

    Args:
        yours: The owner's items to act on now, as Mine lists them.
        behind: The open work waiting on the owner's items (`progress.Progress.behind_owner`).
        left: The work left, which `behind` is a share of.

    Returns:
        The words, without the holding part when nothing waits on the owner; empty when nothing
        is the owner's at all.
    """
    if not yours and not behind:
        return ""
    words = f"Yours {yours} now"
    if not behind:
        return words
    return f"{words} · holding {behind} of {left} left ({percent_of(behind, left)}%)"


def summary_parts(totals: Totals, *, yours: int) -> list[str]:
    """Return the summary's tasks, checkpoints and the owner's part, each counted with its percent.

    Args:
        totals: The figures summed over the projects summarised.
        yours: The owner's items to act on now across them.

    Returns:
        The parts in order; the owner's is left out when nothing is theirs.
    """
    parts = [counted("Tasks", totals.tasks), counted("Checkpoints", totals.checkpoints)]
    owner = owner_part(yours=yours, behind=totals.behind_owner, left=totals.left)
    if owner:
        parts.append(owner)
    return parts
