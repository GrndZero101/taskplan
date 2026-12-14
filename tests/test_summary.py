"""The words of the summary: counts with their percent, and what is the owner's."""

from taskplan.progress import NO_COUNT, Count, Totals
from taskplan.render.summary import counted, owner_part, summary_parts


def _totals(checkpoints: Count = NO_COUNT, behind: int = 0) -> Totals:
    """Return totals of 10 tasks, 4 done, 1 of 3 milestones, with `checkpoints` and `behind`."""
    return Totals(4, 10, 6, 40, Count(1, 3), checkpoints, behind)


def test_a_count_carries_its_floored_percent() -> None:
    assert counted("Tasks", Count(2, 3)) == "Tasks 2/3 (66%)"


def test_a_count_of_nothing_has_no_percent() -> None:
    assert counted("Checkpoints", Count(0, 0)) == "Checkpoints 0/0"


def test_the_owner_part_says_what_is_yours_and_what_it_holds() -> None:
    assert owner_part(yours=30, behind=17, left=260) == "Yours 30 now · holding 17 of 260 left (6%)"


def test_the_owner_part_with_nothing_held_names_only_yours() -> None:
    assert owner_part(yours=3, behind=0, left=12) == "Yours 3 now"


def test_the_owner_part_is_empty_when_nothing_is_the_owners() -> None:
    assert owner_part(yours=0, behind=0, left=12) == ""


def test_the_owner_part_names_what_is_held_even_with_nothing_to_do_now() -> None:
    assert owner_part(yours=0, behind=2, left=8) == "Yours 0 now · holding 2 of 8 left (25%)"


def test_summary_parts_are_tasks_checkpoints_and_the_owners_part() -> None:
    totals = _totals(Count(1, 2), behind=3)
    assert summary_parts(totals, yours=2) == [
        "Tasks 3/8 (37%)",
        "Checkpoints 1/2 (50%)",
        "Yours 2 now · holding 3 of 6 left (50%)",
    ]


def test_summary_parts_leave_out_the_owner_with_nothing_of_theirs() -> None:
    assert summary_parts(_totals(), yours=0) == ["Tasks 4/10 (40%)", "Checkpoints 0/0"]
