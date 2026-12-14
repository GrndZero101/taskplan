"""`tp store import markdown`: bootstrap the store from a hand-written checklist plan, once.

Flow: `parse_plan` reads the markdown line by line. A `## Heading` starts a milestone; a
top-level `- [ ]` / `- [x]` item is a task under the current milestone (or loose, before the
first heading); an indented checkbox item beneath a task becomes one of its acceptance criteria.
Fenced code blocks are skipped. `import_plan` then creates the milestones and tasks through
`creating.add_task`, and marks `[x]` items done (tagged `imported`, since no verify ran). A
milestone whose items are all checked is marked done too.
"""

import dataclasses
import re
from collections.abc import Callable
from datetime import datetime

from .creating import NewTask, Prefixes, add_task
from .docs import DocStore
from .models import Kind, Status, Task, utc_now
from .store import Transaction

IMPORTED_TAG = "imported"
_CHECKBOX = re.compile(r"^(?P<indent>\s*)[-*+]\s+\[(?P<mark>[ xX])\]\s+(?P<text>.+?)\s*$")
_HEADING2 = re.compile(r"^##\s+(?P<text>.+?)\s*#*\s*$")
_LEADING_ID = re.compile(r"^[A-Z][A-Z0-9]*-\d+\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclasses.dataclass
class PlanItem:
    """One checklist item: its title, whether it was checked, and nested criteria."""

    title: str
    checked: bool
    acceptance: list[str] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class PlanSection:
    """A `##` heading and its items; `title` is None for items before the first heading."""

    title: str | None
    items: list[PlanItem] = dataclasses.field(default_factory=list)
    parent: str | None = None


def _clean(text: str) -> str:
    """Return an item or heading with a leading id such as `T-0002 ` stripped."""
    return _LEADING_ID.sub("", text.strip())


def _add_item(sections: list[PlanSection], match: re.Match[str]) -> None:
    """Add a checkbox line as a task, or as a criterion of the previous task when indented."""
    text = _clean(match["text"])
    section = sections[-1]
    if match["indent"] and section.items:
        section.items[-1].acceptance.append(text)
        return
    section.items.append(PlanItem(title=text, checked=match["mark"] != " "))


def parse_plan(text: str) -> list[PlanSection]:
    """Return the sections of a markdown plan, skipping fenced code and empty sections.

    Args:
        text: The markdown plan.

    Returns:
        The sections in file order, with a leading untitled one for items before any heading.
    """
    sections = [PlanSection(title=None)]
    in_fence = False
    for line in text.replace("\r\n", "\n").split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = _HEADING2.match(line)
        if heading is not None:
            sections.append(PlanSection(title=_clean(heading["text"])))
            continue
        item = _CHECKBOX.match(line)
        if item is not None:
            _add_item(sections, item)
    return [section for section in sections if section.items or section.title]


def _mark_done(tx: Transaction, task: Task, stamp: datetime) -> Task:
    """Return the task marked done without a verify run, tagged `imported`."""
    changes = {
        "status": Status.done,
        "done_at": stamp,
        "updated_at": stamp,
        "tags": [*task.tags, IMPORTED_TAG],
    }
    done = task.updated(changes)
    tx.replace(done, "import.done")
    return done


def _import_section(
    tx: Transaction,
    section: PlanSection,
    prefixes: Prefixes,
    docs: DocStore,
    now: Callable[[], datetime],
) -> list[Task]:
    """Return everything created for one section: its milestone (if titled) and its items."""
    created: list[Task] = []
    parent: Task | None = None
    parent_id = section.parent
    if section.title is not None:
        new = NewTask(title=section.title, kind=Kind.milestone, tags=[IMPORTED_TAG])
        parent = add_task(tx, new, tx.allocate_id(prefixes.milestone), docs, now)
        created.append(parent)
        parent_id = parent.id
    for item in section.items:
        new = NewTask(title=item.title, parent=parent_id, acceptance=item.acceptance)
        task = add_task(tx, new, tx.allocate_id(prefixes.task), docs, now)
        created.append(_mark_done(tx, task, now()) if item.checked else task)
    if parent is not None and section.items and all(item.checked for item in section.items):
        created[0] = _mark_done(tx, parent, now())
    return created


def import_plan(
    tx: Transaction,
    sections: list[PlanSection],
    prefixes: Prefixes,
    docs: DocStore,
    now: Callable[[], datetime] = utc_now,
) -> list[Task]:
    """Create every section's milestone and tasks; return them in creation order.

    Args:
        tx: The open transaction.
        sections: The parsed plan.
        prefixes: The id prefixes for new milestones and tasks.
        docs: The doc store, passed to `add_task`.
        now: The clock, replaced in tests.

    Returns:
        The created milestones and tasks, checked ones already marked done.
    """
    created: list[Task] = []
    for section in sections:
        created.extend(_import_section(tx, section, prefixes, docs, now))
    return created
