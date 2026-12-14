"""The three-way merge of one task, field by field, on the raw JSON objects of its three versions.

Working on the raw objects, not on `Task`, keeps every field, including those a newer `tp` added
that this one does not know.

Flow: `merge_fields` decides which side is later (`_ours_is_later`, by `updated_at`), then for
each field (`_field_names`) calls `merge_value`:

- the same on both sides, or changed on one side only: that value;
- `updated_at`, changed on both: the later of the two;
- a list in `LIST_FIELDS` changed on both: `merge_list` — the base's items both sides kept, then
  what ours added, then what theirs added, once each; `questions` are then renumbered apart
  (`_renumber_questions`), so two questions asked on two branches do not share a number;
- any other field changed differently on both: the later side's value, as a `Decision`.

Each decision becomes a note on the task (`_decision_note`) naming the field and the value set
aside, stamped with the later `updated_at`, never the clock, so the same merge always gives the
same result.
"""

import dataclasses
import json
from datetime import datetime
from enum import Enum
from typing import Any

from .merge_sides import Sides

type RawTask = dict[str, Any]

# Lists both sides may add to: their items are combined, not chosen between.
LIST_FIELDS = frozenset({
    "notes",
    "questions",
    "files",
    "tags",
    "refs",
    "acceptance",
    "depends_on",
    "docs",
    "attestations",
    "allow_paths",
    "waits_on",
    "replaced_by",
})
LATEST_FIELD = "updated_at"
NOTES_FIELD = "notes"
QUESTIONS_FIELD = "questions"


class Missing(Enum):
    """A field one version of a task does not hold at all."""

    ABSENT = "absent"


ABSENT = Missing.ABSENT


@dataclasses.dataclass(frozen=True)
class Decision:
    """A field both sides changed differently: the value the merge kept and the one set aside."""

    field: str
    kept: Any
    set_aside: Any


@dataclasses.dataclass(frozen=True)
class FieldMerge:
    """The merged value of one field (`ABSENT` to leave it out), and the decision, if one was made."""

    value: Any
    decision: Decision | None = None


@dataclasses.dataclass(frozen=True)
class FieldsMerge:
    """One merged task as a raw JSON object, and the fields whose value the merge decided."""

    task: RawTask
    decided: list[str]


def merge_fields(sides: Sides[RawTask]) -> FieldsMerge:
    """Merge three versions of one task field by field, noting each value the merge set aside.

    Args:
        sides: The task as the base, ours and theirs hold it, as raw JSON objects.

    Returns:
        The merged task, with a note for each field both sides changed differently, and the
        names of those fields.
    """
    ours_wins = _ours_is_later(sides.ours, sides.theirs)
    merged: RawTask = {}
    decisions: list[Decision] = []
    for name in _field_names(sides):
        values = Sides(
            sides.base.get(name, ABSENT),
            sides.ours.get(name, ABSENT),
            sides.theirs.get(name, ABSENT),
        )
        result = merge_value(name, values, ours_wins=ours_wins)
        if result.value is not ABSENT:
            merged[name] = result.value
        if result.decision is not None:
            decisions.append(result.decision)
    stamp = sides.ours[LATEST_FIELD] if ours_wins else sides.theirs[LATEST_FIELD]
    notes = [_decision_note(decision, stamp) for decision in decisions]
    if notes:
        merged[NOTES_FIELD] = [*merged.get(NOTES_FIELD, []), *notes]
    return FieldsMerge(task=merged, decided=[decision.field for decision in decisions])


def merge_value(name: str, values: Sides[Any], *, ours_wins: bool) -> FieldMerge:
    """Merge the three values of one field.

    Args:
        name: The field's name.
        values: Its value in the base, ours and theirs; `ABSENT` where a version lacks it.
        ours_wins: Whether ours is the later side, kept when both changed the field differently.

    Returns:
        The merged value, and the decision when the merge had to choose a side.
    """
    base, ours, theirs = values
    if theirs in (ours, base):
        return FieldMerge(ours)
    if ours == base:
        return FieldMerge(theirs)
    if name == LATEST_FIELD:
        return FieldMerge(max(ours, theirs, key=_timestamp))
    if name in LIST_FIELDS:
        merged = merge_list(_as_list(base), _as_list(ours), _as_list(theirs))
        return FieldMerge(_renumber_questions(merged) if name == QUESTIONS_FIELD else merged)
    kept, set_aside = (ours, theirs) if ours_wins else (theirs, ours)
    return FieldMerge(kept, Decision(field=name, kept=kept, set_aside=set_aside))


def merge_list(base: list[Any], ours: list[Any], theirs: list[Any]) -> list[Any]:
    """Merge three versions of a list: the base's items, then ours, then theirs, once each.

    An item of the base that either side removed stays removed.

    Args:
        base: The list in the common ancestor.
        ours: The list on our side.
        theirs: The list on their side.

    Returns:
        The base's items both sides kept, then the items ours added, then those theirs added,
        without duplicates.
    """
    merged: list[Any] = []
    for item in base:
        kept = item in ours and item in theirs
        if kept and item not in merged:
            merged.append(item)
    for item in [*ours, *theirs]:
        if item not in base and item not in merged:
            merged.append(item)
    return merged


def _field_names(sides: Sides[RawTask]) -> list[str]:
    """Return every field any version holds: the base's, then ours' new ones, then theirs'."""
    names: list[str] = []
    for version in sides:
        names.extend(name for name in version if name not in names)
    return names


def _ours_is_later(ours: RawTask, theirs: RawTask) -> bool:
    """Return True when ours was updated at or after theirs; a tie keeps ours."""
    return _timestamp(ours[LATEST_FIELD]) >= _timestamp(theirs[LATEST_FIELD])


def _timestamp(value: str) -> datetime:
    """Return the instant a stored timestamp such as `2026-12-01T09:00:00Z` names."""
    return datetime.fromisoformat(value)


def _as_list(value: Any) -> list[Any]:  # noqa: ANN401 - a raw JSON value, any type
    """Return a list field's value, an absent field as the empty list."""
    return [] if value is ABSENT else list(value)


def _renumber_questions(questions: list[Any]) -> list[Any]:
    """Return `questions` with each number used before given the next free one, in order."""
    highest = max((question.get("n", 0) for question in questions), default=0)
    seen: set[int] = set()
    renumbered: list[Any] = []
    for question in questions:
        number = question.get("n", 0)
        if number in seen:
            highest += 1
            number = highest
            question = question | {"n": number}  # noqa: PLW2901 - the renumbered copy
        seen.add(number)
        renumbered.append(question)
    return renumbered


def _decision_note(decision: Decision, stamp: str) -> RawTask:
    """Return the note recording a field the merge decided, stamped with the later change."""
    text = (
        f"merge: both branches changed {decision.field}; kept {_shown(decision.kept)} from the"
        f" later change and set aside {_shown(decision.set_aside)}"
    )
    return {"ts": stamp, "text": text}


def _shown(value: Any) -> str:  # noqa: ANN401 - a raw JSON value, any type
    """Return a field's value as JSON, or `unset` for a field a version lacks."""
    if value is ABSENT:
        return "unset"
    return json.dumps(value, ensure_ascii=False)
