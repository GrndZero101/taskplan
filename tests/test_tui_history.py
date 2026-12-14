"""The tab history: Escape walks back through every step, like a browser."""

from taskplan.tui.history import History, Step
from taskplan.tui.keys import Tab


def test_back_walks_the_spec_example() -> None:
    history = History(Step(Tab.projects))
    history.push(Step(Tab.projects))
    history.push(Step(Tab.project, "identity"))
    history.push(Step(Tab.unlock, "identity:M-0003"))
    history.push(Step(Tab.project, "platform"))
    assert history.back() == Step(Tab.unlock, "identity:M-0003")
    assert history.back() == Step(Tab.project, "identity")
    assert history.back() == Step(Tab.projects)
    assert history.back() is None
    assert history.current == Step(Tab.projects)


def test_same_step_is_not_pushed_twice() -> None:
    history = History(Step(Tab.projects))
    history.push(Step(Tab.mine))
    history.push(Step(Tab.mine))
    assert history.current == Step(Tab.mine)
    assert history.back() == Step(Tab.projects)
    assert history.back() is None


def test_a_new_subject_is_a_new_step() -> None:
    history = History(Step(Tab.unlock, "identity:M-0003"))
    history.push(Step(Tab.unlock, "identity:T-0001"))
    assert history.back() == Step(Tab.unlock, "identity:M-0003")
