"""The unlock walk: everything that stands between a target task and done, across projects.

`build_unlock` starts at a qualified target. A closed target is a `met` root with nothing beneath.
An open one is walked by `_walk_from` with an explicit stack of `_Frame`s, never by recursion, so
a chain thousands deep cannot overflow Python's stack. A frame is one open task being walked: it
holds the `_Ref`s to what lies beneath it, from `_beneath`, and the nodes resolved so far. The loop
takes the top frame's next ref and resolves it with `_step`: a leaf is added to the frame's
children at once; an open task becomes a new frame on top. A frame with no refs left is finished
by `_finish`, which labels it, and its node joins the children of the frame below. Refs are
resolved one at a time, in order, each after the whole walk of the one before, so the `seen` map
fills in the same order a depth-first recursion would fill it. What a ref resolves to:

- a milestone's open children and the task's open `depends_on`, in its own project, through
  `_local_step` (a cancelled dependency is closed work and not shown; an id naming nothing is a
  `missing` leaf);
- each `waits_on` entry, through `_wait_step`, resolved with the same `WaitReader` `tp task start` uses,
  then sorted by `_resolved_wait`. Done on its project's `main_ref` it is a `met` leaf; cancelled,
  on `main_ref` or in the working store, it can never be met, so it is a `stuck` leaf with detail
  "cancelled", not walked; open, it is walked from that project's working store; missing on
  `main_ref` but present in the working store it is walked too, flagged `not_on_main`; done in
  the working store only it is a `done_not_on_main` leaf; and an entry that resolves to nothing,
  or whose project cannot be read, is a `missing` or `unreadable` leaf (`_unresolved`); an
  unreadable project's leaf carries why, from `unreadable`, when the caller knows.

Every task node is labelled by `_task_label`, in this order:

1. A task's own stopping state wins whatever lies beneath it: blocked is `blocked`, a pending
   decision is `you`, a cancelled dependency is `stuck`. Its open work is still walked beneath it.
2. A task with a child node other than `met` is `waiting`, an inner node. A `repeat` of a node
   labelled `met` counts as met (`_is_met`), so a met wait reached twice holds nothing up.
3. Any other task is a leaf, labelled by who can act (`_leaf_label`, from `taskstate.state_of`):
   you or agent. A task whose waits are all met keeps its `met` children for display.

`not_on_main` is a flag on the node, not a label: a planned task reads as planned and is still
labelled by who can act, or `waiting`, like any other.

The walk shares one `seen` map of qualified ids (`_enter`): a node reached a second time is a
`repeat`, shown but never expanded, so a cycle or a shared dependency cannot loop. Once resolved,
each node's label is kept there (`_record`), None while it is still being walked. Each project's
`held` set is computed once (`_held`). Finally `preorder` feeds `leaves`, the count of each
node's label, `waiting` and `repeat` excepted, and `projects`. `unlock_data` gives the tree as
nested JSON. `preorder` and `unlock_data` use a stack too, as do the CLI's and the TUI's layouts.
"""

import dataclasses
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Any, Literal, NamedTuple

from .errors import task_not_found
from .models import CLOSED, Status, Task
from .projects import split_qualified
from .taskstate import AGENT, YOURS, State, state_of
from .transitions import open_children, open_dependencies
from .waits import WaitReader, WaitState, unsatisfied

type Label = Literal[
    "you",
    "agent",
    "blocked",
    "stuck",
    "parked",
    "waiting",
    "met",
    "done_not_on_main",
    "missing",
    "unreadable",
    "repeat",
]


@dataclasses.dataclass(frozen=True)
class UnlockNode:
    """One node of the walk: a task, or a wait that cannot be walked into.

    `not_on_main` marks a task reached through a wait that its project's `main_ref` does not hold
    yet, though its working store does: planned, not broken.
    """

    id: str
    title: str
    label: Label
    detail: str | None
    children: tuple[UnlockNode, ...]
    not_on_main: bool = False


@dataclasses.dataclass(frozen=True)
class UnlockTree:
    """The walk from a target: its root, the leaves counted by label, and the projects it spans."""

    root: UnlockNode
    leaves: dict[str, int]
    projects: tuple[str, ...]


@dataclasses.dataclass
class _Walk:
    """What the walk reads, and what it has met so far."""

    stores: Mapping[str, Mapping[str, Task]]
    reader: WaitReader
    unreadable: Mapping[str, str] = dataclasses.field(default_factory=dict)
    seen: dict[str, Label | None] = dataclasses.field(default_factory=dict)
    held: dict[str, set[str]] = dataclasses.field(default_factory=dict)


def _leaf(node_id: str, title: str, label: Label, detail: str | None = None) -> UnlockNode:
    """Return a node with no children."""
    return UnlockNode(node_id, title, label, detail, ())


def _held(walk: _Walk, project: str) -> set[str]:
    """Return the ids of `project`'s tasks waiting on another project, computed once."""
    if project not in walk.held:
        tasks = walk.stores[project]
        walk.held[project] = set(unsatisfied(tasks.values(), walk.reader))
    return walk.held[project]


def _enter(walk: _Walk, node_id: str, title: str) -> UnlockNode | None:
    """Return a `repeat` node when `node_id` was reached before; else mark it seen, return None."""
    if node_id in walk.seen:
        return _leaf(node_id, title, "repeat")
    walk.seen[node_id] = None
    return None


def _record(walk: _Walk, node: UnlockNode) -> UnlockNode:
    """Return `node`, keeping the label it resolved to for a repeat of it to read."""
    walk.seen[node.id] = node.label
    return node


def _is_met(walk: _Walk, node: UnlockNode) -> bool:
    """Return True for a `met` node, or a `repeat` of a node that resolved to `met`."""
    if node.label == "repeat":
        return walk.seen.get(node.id) == "met"
    return node.label == "met"


def _leaf_label(state: State) -> Label:
    """Return who can act on an open task: parked work is set aside, anything else no one can move is stuck."""
    if state in YOURS:
        return "you"
    if state in AGENT:
        return "agent"
    if state is State.blocked:
        return "blocked"
    if state is State.parked:
        return "parked"
    return "stuck"


def _task_label(walk: _Walk, state: State, children: tuple[UnlockNode, ...]) -> Label:
    """Return an open task's label: its own stopping state, else `waiting` over open work."""
    if state in {State.blocked, State.needs_decision, State.stuck, State.parked}:
        return _leaf_label(state)
    for child in children:
        if not _is_met(walk, child):
            return "waiting"
    return _leaf_label(state)


class _Ref(NamedTuple):
    """One thing an open task waits on, not yet resolved: a local id, or a `waits_on` entry."""

    local: bool
    project: str
    key: str


@dataclasses.dataclass
class _Frame:
    """One open task being walked: what lies beneath it, and the nodes resolved so far.

    `record` is False only for the target, which `build_unlock` marked seen itself.
    """

    project: str
    task: Task
    refs: Iterator[_Ref]
    not_on_main: bool = False
    record: bool = True
    children: list[UnlockNode] = dataclasses.field(default_factory=list)


def _beneath(walk: _Walk, project: str, task: Task) -> list[_Ref]:
    """Return what `task` waits on: open children, open dependencies, then its waits."""
    tasks = walk.stores[project]
    refs: list[_Ref] = []
    for child_id in open_children(task, tasks):
        refs.append(_Ref(local=True, project=project, key=child_id))
    for dep_id in open_dependencies(task, tasks):
        dep = tasks.get(dep_id)
        if dep is not None and dep.status is Status.cancelled:
            continue
        refs.append(_Ref(local=True, project=project, key=dep_id))
    for entry in task.waits_on:
        refs.append(_Ref(local=False, project=project, key=entry))
    return refs


def _frame(walk: _Walk, project: str, task: Task, *, not_on_main: bool = False) -> _Frame:
    """Return the frame of open `task`, its refs read now; `not_on_main` flags it as planned."""
    refs = iter(_beneath(walk, project, task))
    return _Frame(project, task, refs, not_on_main)


def _finish(walk: _Walk, frame: _Frame) -> UnlockNode:
    """Return the node of a frame whose refs are all resolved, labelled, and recorded if due."""
    project = frame.project
    task = frame.task
    children = tuple(frame.children)
    state = state_of(task, walk.stores[project], _held(walk, project))
    label = _task_label(walk, state, children)
    node_id = f"{project}:{task.id}"
    node = UnlockNode(node_id, task.title, label, None, children, frame.not_on_main)
    return _record(walk, node) if frame.record else node


def _local_step(walk: _Walk, project: str, task_id: str) -> UnlockNode | _Frame:
    """Return the leaf of a child or dependency `task_id` in `project`, or its frame to walk."""
    node_id = f"{project}:{task_id}"
    task = walk.stores[project].get(task_id)
    repeat = _enter(walk, node_id, task.title if task is not None else "")
    if repeat is not None:
        return repeat
    if task is None:
        return _record(walk, _leaf(node_id, "", "missing", f"no {task_id} in {project}"))
    return _frame(walk, project, task)


def _wait_step(walk: _Walk, entry: str) -> UnlockNode | _Frame:
    """Return the leaf of one `waits_on` entry, or the frame of the task it walks into."""
    qualified = split_qualified(entry)
    project = qualified.project or ""
    node_id = f"{project}:{qualified.id}"
    working = walk.stores.get(project, {}).get(qualified.id)
    title = working.title if working is not None else ""
    repeat = _enter(walk, node_id, title)
    if repeat is not None:
        return repeat
    found = _resolved_wait(walk, node_id, walk.reader.state_of(entry), working)
    return _record(walk, found) if isinstance(found, UnlockNode) else found


def _step(walk: _Walk, ref: _Ref) -> UnlockNode | _Frame:
    """Return what `ref` resolves to: a finished leaf, or a frame to walk next."""
    if ref.local:
        return _local_step(walk, ref.project, ref.key)
    return _wait_step(walk, ref.key)


def _walk_from(walk: _Walk, project: str, task: Task) -> UnlockNode:
    """Return the node of open `task`, everything beneath it walked depth first, without recursion."""
    stack = [dataclasses.replace(_frame(walk, project, task), record=False)]
    while True:
        top = stack[-1]
        ref = next(top.refs, None)
        if ref is not None:
            found = _step(walk, ref)
            if isinstance(found, _Frame):
                stack.append(found)
            else:
                top.children.append(found)
            continue
        node = _finish(walk, stack.pop())
        if not stack:
            return node
        stack[-1].children.append(node)


def _unresolved(walk: _Walk, node_id: str, state: WaitState) -> UnlockNode:
    """Return the leaf of a wait open or missing on `main_ref` that its working store lacks.

    A store that was not read might hold the task, so its wait is `unreadable`, never `missing`.
    """
    if state.project not in walk.stores:
        unread = f"{state.project}'s working store was not read"
        why = walk.unreadable.get(state.project, unread)
        return _leaf(node_id, "", "unreadable", why)
    if state.state == "missing":
        return _leaf(node_id, "", "missing", state.detail)
    return _leaf(node_id, "", "missing", f"no {state.id} in {state.project}'s working store")


def _is_cancelled(state: WaitState, working: Task | None) -> bool:
    """Return True when a wait's task is cancelled on `main_ref` or in its working store."""
    if state.status == Status.cancelled.value:
        return True
    return working is not None and working.status is Status.cancelled


def _resolved_wait(
    walk: _Walk, node_id: str, state: WaitState, working: Task | None
) -> UnlockNode | _Frame:
    """Return the leaf of a wait as `state` resolves it, or the frame of its open working task."""
    title = working.title if working is not None else ""
    if state.state == "done":
        return _leaf(node_id, title, "met")
    if state.state == "unavailable":
        return _leaf(node_id, "", "unreadable", state.detail)
    if _is_cancelled(state, working):
        return _leaf(node_id, title, "stuck", "cancelled")
    if working is None:
        return _unresolved(walk, node_id, state)
    if working.status is Status.done:
        return _leaf(node_id, title, "done_not_on_main")
    return _frame(walk, state.project, working, not_on_main=state.state == "missing")


def preorder(node: UnlockNode) -> Iterator[UnlockNode]:
    """Yield `node`, then each node beneath it, depth first, with a stack rather than recursion.

    Args:
        node: The node to start from.

    Yields:
        Each node, a parent before its children, children in order.
    """
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def _count_leaves(root: UnlockNode) -> dict[str, int]:
    """Return how many nodes carry each label, the inner `waiting` and a `repeat` excepted."""
    counts: Counter[str] = Counter()
    for node in preorder(root):
        if node.label not in {"waiting", "repeat"}:
            counts[node.label] += 1
    return dict(counts)


def _projects(root: UnlockNode) -> tuple[str, ...]:
    """Return the distinct projects of the tree's nodes, sorted."""
    found: set[str] = set()
    for node in preorder(root):
        found.add(split_qualified(node.id).project or "")
    return tuple(sorted(found))


def build_unlock(
    target: str,
    stores: Mapping[str, Mapping[str, Task]],
    reader: WaitReader,
    *,
    unreadable: Mapping[str, str] | None = None,
) -> UnlockTree:
    """Return what stands between `target` and done, walked across projects.

    Args:
        target: A qualified id, such as `api:M-0002`.
        stores: Each readable project's working tasks, by project name, then by id.
        reader: Resolves `waits_on` entries against each project's `main_ref`.
        unreadable: Why each registered project that could not be read was not, by name, such
            as `E_VALIDATION: bad config`; a wait into one carries it as its leaf's detail.

    Returns:
        The tree from the target, its leaves counted by label, and the projects it spans.

    Raises:
        TpError: `E_NOT_FOUND` when `target` names no project in `stores`, or no task in it.
    """  # noqa: DOC501, DOC502 - ruff reads `raise task_not_found(...)` as a class; it raises TpError
    qualified = split_qualified(target)
    project = qualified.project or ""
    task = stores.get(project, {}).get(qualified.id)
    if task is None:
        raise task_not_found(target)
    node_id = f"{project}:{task.id}"
    if task.status in CLOSED:
        return UnlockTree(_leaf(node_id, task.title, "met"), {}, (project,))
    walk = _Walk(stores, reader, unreadable or {}, seen={node_id: None})
    root = _walk_from(walk, project, task)
    return UnlockTree(root, _count_leaves(root), _projects(root))


# How each label reads, in `Label` order; the summary and the tree lines both use it.
LABEL_WORDS: dict[str, str] = {
    "you": "you",
    "agent": "agent",
    "blocked": "blocked",
    "stuck": "stuck",
    "parked": "parked",
    "waiting": "waiting",
    "met": "met",
    "done_not_on_main": "done, not on main",
    "missing": "missing",
    "unreadable": "can't read",
    "repeat": "see above",
}

# What a node reached through a wait that its project's `main_ref` does not hold yet adds to its
# label, in the tree lines and the Unlock rows alike.
NOT_ON_MAIN = " (not on main yet)"

# The summary's order: the problems first, so a narrow screen never hides them, then who can act,
# then the rest. `waiting` and `repeat` are never counted, and `met` is not left (spec section 4.3):
# the tree still shows it.
SUMMARY_ORDER: tuple[Label, ...] = (
    "unreadable",
    "missing",
    "stuck",
    "blocked",
    "you",
    "agent",
    "done_not_on_main",
    "parked",
)


def summary_text(tree: UnlockTree) -> str:
    """Return the one-line summary: what is left by label, then how many projects it spans.

    Args:
        tree: The walk to summarise.

    Returns:
        `left: 1 can't read · 3 you · 6 agent · across 3 projects`, problems first in
        `SUMMARY_ORDER`; `nothing left · across N projects` when no count is set.
    """
    parts: list[str] = []
    for label in SUMMARY_ORDER:
        count = tree.leaves.get(label, 0)
        if count:
            parts.append(f"{count} {LABEL_WORDS[label]}")
    left = f"left: {' · '.join(parts)}" if parts else "nothing left"
    return f"{left} · across {len(tree.projects)} projects"


def _one_node_data(node: UnlockNode) -> dict[str, Any]:
    """Return `node` alone as a JSON-ready dict, its `children` list still empty."""
    return {
        "id": node.id,
        "title": node.title,
        "label": node.label,
        "detail": node.detail,
        "not_on_main": node.not_on_main,
        "children": [],
    }


def _node_data(root: UnlockNode) -> dict[str, Any]:
    """Return `root` and everything beneath it as nested JSON-ready dicts, without recursion."""
    top = _one_node_data(root)
    stack = [(root, top)]
    while stack:
        node, data = stack.pop()
        for child in node.children:
            child_data = _one_node_data(child)
            data["children"].append(child_data)
            stack.append((child, child_data))
    return top


def unlock_data(tree: UnlockTree) -> dict[str, Any]:
    """Return `tree` as JSON-ready data: the nested nodes, the leaf counts and the projects.

    Args:
        tree: The walk to describe.

    Returns:
        `root` (each node's id, title, label, detail, not_on_main and children), `leaves` and
        `projects`.
    """
    return {
        "root": _node_data(tree.root),
        "leaves": dict(tree.leaves),
        "projects": list(tree.projects),
    }
