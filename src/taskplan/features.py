"""The features this `tp` knows, and which of them a store's data uses.

A feature switched on by a setting is safe from an older `tp` by contract: every version refuses a
`config.toml` naming a setting it does not know. A feature switched on by *data*, such as a task
field an older `tp` would read and ignore, is not. Such a feature is *registered*: while any task
uses it, its name is listed in the store's `features = [...]` line (`feature_line.py`), and a `tp`
that does not know a name in that line refuses to write to the store (`compat.py`).

`KNOWN` lists every feature introduced after 0.2.0, whatever switches it on, for `tp store features`.
0.2.0's own features (checkpoints, refs, branch, verify output) are the baseline and are not
listed. `data_features_used` returns the registered features the given tasks use, through one
detector per feature in `_DETECTORS`.
"""

import dataclasses
from collections.abc import Callable, Iterable
from typing import Literal

from .decisions import is_decision
from .models import Owner, Task
from .parked import is_parked

type Switch = Literal["setting", "data"]


@dataclasses.dataclass(frozen=True)
class Feature:
    """One feature: its name, the version that introduced it, and what switches it on.

    `registered` features are recorded in the store's `features` line while data uses them.
    `settings` names the settings that switch on a feature switched on by a setting.
    """

    name: str
    introduced: str
    switch: Switch
    summary: str
    settings: tuple[str, ...] = ()
    registered: bool = False


KNOWN: tuple[Feature, ...] = (
    Feature(
        name="visibility",
        introduced="0.4.0",
        switch="setting",
        summary="a private store may name private projects; a public one only public ones",
        settings=("visibility",),
    ),
    Feature(
        name="min-tp-version",
        introduced="0.3.0",
        switch="setting",
        summary="refuse writes from a tp older than the project names",
        settings=("min_tp_version",),
    ),
    Feature(
        name="path-rules",
        introduced="0.3.0",
        switch="setting",
        summary="protect paths from change, and tag a task by the paths it changed",
        settings=("path_rules",),
    ),
    Feature(
        name="signoffs",
        introduced="0.3.0",
        switch="setting",
        summary="roles that must sign off a task carrying a tag before it closes",
        settings=("signoff_rules",),
    ),
    Feature(
        name="max-rounds",
        introduced="0.3.0",
        switch="setting",
        summary="block a task after too many fix rounds",
        settings=("max_rounds",),
    ),
    Feature(
        name="brief",
        introduced="0.3.0",
        switch="setting",
        summary="tp task brief: a task with the doc sections it names, within a budget",
        settings=("brief_max_chars",),
    ),
    Feature(
        name="checkpoint-after-tags",
        introduced="0.3.0",
        switch="setting",
        summary="work carrying a tag needs a checkpoint after it; tp task done may add one",
        settings=("checkpoint_after_tags", "auto_checkpoint"),
    ),
    Feature(
        name="preflight",
        introduced="0.3.0",
        switch="setting",
        summary="tp store preflight's commands, and running it on tp task start",
        settings=("preflight", "preflight_on_start", "preflight_allow_main"),
    ),
    Feature(
        name="branch-helpers",
        introduced="0.3.0",
        switch="setting",
        summary="names for the branch of tp task start --branch and the commit of --commit-plan",
        settings=("branch_template", "plan_commit_template"),
    ),
    Feature(
        name="runs",
        introduced="0.3.0",
        switch="data",
        summary="tp run: group a run's events and report on it; safe for an older tp to ignore",
    ),
    Feature(
        name="stats",
        introduced="0.3.0",
        switch="setting",
        summary="tp store stats: measures per tag, kind, milestone, actor or meta value",
        settings=("stats_meta_keys",),
    ),
    Feature(
        name="needs-decision",
        introduced="0.3.0",
        switch="data",
        summary="a task blocked on a decision stays blocked while its questions are open",
        registered=True,
    ),
    Feature(
        name="waits-on",
        introduced="0.4.0",
        switch="data",
        summary="a task waits on a task in another registered project, done on its main_ref",
        registered=True,
    ),
    Feature(
        name="focus",
        introduced="0.5.0",
        switch="data",
        summary="tp plan focus marks milestones to finish; next offers their work first; safe to ignore",
    ),
    Feature(
        name="owner",
        introduced="0.5.0",
        switch="data",
        summary="a task the owner must do is never handed to the agent",
        registered=True,
    ),
    Feature(
        name="require-parent",
        introduced="0.7.0",
        switch="setting",
        summary=(
            "every open task and checkpoint sits under a milestone; tp plan reconcile sorts the rest"
        ),
        settings=("require_parent",),
    ),
    Feature(
        name="parked",
        introduced="0.8.0",
        switch="data",
        summary="a parked task is off the critical path: never handed out, never counted",
        registered=True,
    ),
    Feature(
        name="decisions",
        introduced="0.9.0",
        switch="data",
        summary="a question with options is a decision, settled, delegated or reworked",
        registered=True,
    ),
    Feature(
        name="full-output",
        introduced="0.10.0",
        switch="setting",
        summary=(
            "--json is lean: write commands acknowledge, tp task list prints rows of open tasks, empty"
            " fields are left out; full (--full, TP_FULL) prints 0.9.0's output"
        ),
        settings=("full",),
    ),
    Feature(
        name="clone-ids",
        introduced="0.10.0",
        switch="data",
        summary=(
            "ids come from a mark in the git common directory, so no two worktrees or branches"
            " of a clone hand out one id; an older tp ignores the mark"
        ),
    ),
    Feature(
        name="status-since",
        introduced="0.11.0",
        switch="data",
        summary=(
            "each task records when it entered its status, so tp shows how long it has stood;"
            " an older tp would change a status without it"
        ),
        registered=True,
    ),
    Feature(
        name="merge-driver",
        introduced="0.10.0",
        switch="data",
        summary=(
            "tp init names tp merge-file in .gitattributes and the clone's git config, so .plan/"
            " merges task by task; tp store renumber parts two tasks given one id"
        ),
    ),
)


def _uses_needs_decision(task: Task) -> bool:
    """Return True when `task` is blocked on a decision."""
    return task.needs_decision


def _uses_waits_on(task: Task) -> bool:
    """Return True when `task` waits on a task in another project."""
    return bool(task.waits_on)


def _uses_owner(task: Task) -> bool:
    """Return True when `task` is stored as the owner's to do."""
    return task.owner is Owner.human


def _uses_decisions(task: Task) -> bool:
    """Return True when a question on `task` has options."""
    return any(is_decision(question) for question in task.questions)


def _uses_parked(task: Task) -> bool:
    """Return True when `task` is parked."""
    return is_parked(task)


def _uses_status_since(task: Task) -> bool:
    """Return True when `task` records when it entered its status."""
    return task.status_since is not None


_DETECTORS: dict[str, Callable[[Task], bool]] = {
    "decisions": _uses_decisions,
    "needs-decision": _uses_needs_decision,
    "owner": _uses_owner,
    "parked": _uses_parked,
    "status-since": _uses_status_since,
    "waits-on": _uses_waits_on,
}


def known_names() -> set[str]:
    """Return the name of every feature this `tp` knows.

    Returns:
        The names of the known features.
    """
    return {feature.name for feature in KNOWN}


def data_features_used(tasks: Iterable[Task]) -> list[str]:
    """Return the registered features `tasks` use, sorted by name.

    Args:
        tasks: The tasks to inspect.

    Returns:
        The names of the data features at least one task uses.
    """
    remaining = list(tasks)
    used: list[str] = []
    for name in sorted(_DETECTORS):
        detector = _DETECTORS[name]
        if any(detector(task) for task in remaining):
            used.append(name)
    return used


def feature_by_name(name: str) -> Feature | None:
    """Return the feature called `name`, or None when this `tp` does not know it.

    Args:
        name: The feature's name.

    Returns:
        The feature, or None when `name` is not known.
    """
    for feature in KNOWN:
        if feature.name == name:
            return feature
    return None
