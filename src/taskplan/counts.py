"""Count a project's open work by who holds it: the owner, an agent, a snag, or a wait.

`holder_counts` gives each task its one state (`taskstate.state_of`) and tallies the open ones
into four buckets. Closed tasks and tasks that only wait on others count nowhere.
"""

import dataclasses
from collections.abc import Collection, Mapping

from .models import Task
from .taskstate import AGENT, YOURS, State, state_of


@dataclasses.dataclass(frozen=True)
class HolderCounts:
    """How many open tasks each holder has."""

    yours: int
    agents: int
    blocked_or_stuck: int
    held: int


def holder_counts(tasks: Mapping[str, Task], held: Collection[str]) -> HolderCounts:
    """Return how many open tasks the owner, the agents, a snag and a wait each hold.

    Args:
        tasks: Every task of the project, by id.
        held: The ids of tasks with unsatisfied waits.

    Returns:
        The four counts; closed and `waiting` tasks are in none.
    """
    states = [state_of(task, tasks, held) for task in tasks.values()]
    return HolderCounts(
        yours=sum(1 for state in states if state in YOURS),
        agents=sum(1 for state in states if state in AGENT),
        blocked_or_stuck=sum(1 for state in states if state in (State.blocked, State.stuck)),
        held=sum(1 for state in states if state is State.held),
    )
