"""What a three-way merge of a plan file takes and gives: three sides in, one file out.

Git hands a merge driver three versions of a file: the common ancestor (`base`), the branch being
merged into (`ours`) and the branch coming in (`theirs`). `merge_tasks` and `merge_events` take
them as a `Sides` and return a `MergedFile`; `commands/merge_file.py` writes its text to `ours`.
"""

import dataclasses
from typing import NamedTuple


class Sides[T](NamedTuple):
    """The three versions of one thing a three-way merge compares."""

    base: T
    ours: T
    theirs: T


@dataclasses.dataclass(frozen=True)
class MergedFile:
    """The merged text of a plan file, how many lines it holds, and the tasks a merge decided.

    `decided` names each task where both sides changed one field differently, so the merge kept
    the later side and recorded the other in a note.
    """

    text: str
    lines: int
    decided: list[str] = dataclasses.field(default_factory=list)
