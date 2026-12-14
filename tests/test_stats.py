"""`tp store stats`: measures of closed tasks per tag, kind, milestone, closing actor or meta value."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from taskplan.models import Task
from taskplan.stats import StatsQuery, compute_stats
from tests.helpers import OK_CMD, Runner

START = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def _close(tp: Runner, title: str, *args: str) -> None:
    """Add a task with `args`, start it and close it."""
    created = tp("--json", "add", title, "--verify", OK_CMD, *args).data["id"]
    tp("start", created)
    assert tp("done", created).code == 0


def _groups(result_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index the groups of a `tp store stats --json` result by name."""
    groups = result_data["groups"]
    assert isinstance(groups, list)
    return {group["group"]: group for group in groups}


def test_by_tag_counts_each_group(tp: Runner, store_root: Path) -> None:
    del store_root
    _close(tp, "One", "--tag", "a")
    _close(tp, "Two", "--tag", "a")
    _close(tp, "Three", "--tag", "b")
    tp("add", "Open", "--tag", "a")
    groups = _groups(tp("--json", "stats", "--by", "tag").data)
    assert (groups["a"]["closed"], groups["b"]["closed"]) == (2, 1)
    assert groups["a"]["median_s"] is not None
    assert _groups(tp("--json", "stats").data)["all"]["closed"] == 3


def _timed(task_id: str, minutes: int, tag: str) -> Task:
    """Return a done task that took `minutes`, tagged `tag`."""
    return Task(
        id=task_id,
        title=task_id,
        status="done",
        tags=[tag],
        created_at=START,
        updated_at=START,
        started_at=START,
        done_at=START + timedelta(minutes=minutes),
    )


def test_median_and_total_durations() -> None:
    tasks = {
        "T-0001": _timed("T-0001", 10, "a"),
        "T-0002": _timed("T-0002", 30, "a"),
        "T-0003": _timed("T-0003", 5, "b"),
    }
    groups = {group.group: group for group in compute_stats(tasks, [], StatsQuery(by="tag"))}
    assert (groups["a"].median_s, groups["a"].total_s) == (1200.0, 2400.0)
    assert (groups["b"].median_s, groups["b"].closed) == (300.0, 1)


def test_meta_keys_are_summed_and_non_numbers_ignored(tp: Runner, store_root: Path) -> None:
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write('stats_meta_keys = ["tokens"]\n')
    _close(tp, "One", "--meta", "tokens=1200")
    _close(tp, "Two", "--meta", "tokens=300.5")
    _close(tp, "Three", "--meta", "tokens=abc")
    tokens = _groups(tp("--json", "stats").data)["all"]["meta"]["tokens"]
    assert tokens == {"total": 1500.5, "counted": 2, "ignored": 1}


def test_a_run_counts_only_the_tasks_closed_in_it(tp: Runner, store_root: Path) -> None:
    del store_root
    _close(tp, "Before")
    tp("run", "start")
    _close(tp, "During")
    tp("run", "end")
    _close(tp, "After")
    assert _groups(tp("--json", "stats", "--run", "R-0001").data)["all"]["closed"] == 1


def test_by_actor_uses_who_closed_each_task(
    tp: Runner, store_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store_root
    monkeypatch.setenv("TP_ACTOR", "builder/model-a")
    _close(tp, "One")
    monkeypatch.setenv("TP_ACTOR", "builder/model-b")
    _close(tp, "Two")
    _close(tp, "Three")
    groups = _groups(tp("--json", "stats", "--by", "actor").data)
    assert {name: group["closed"] for name, group in groups.items()} == {
        "builder/model-a": 1,
        "builder/model-b": 2,
    }


def test_by_meta_groups_by_a_value(tp: Runner, store_root: Path) -> None:
    del store_root
    _close(tp, "One", "--meta", "model=x")
    _close(tp, "Two")
    groups = _groups(tp("--json", "stats", "--by", "meta:model").data)
    assert sorted(groups) == ["(none)", "x"]


def test_an_unknown_grouping_is_a_usage_error(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "stats", "--by", "colour")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_since_leaves_out_earlier_tasks() -> None:
    tasks = {"T-0001": _timed("T-0001", 10, "a")}
    query = StatsQuery(since=START + timedelta(days=1))
    assert compute_stats(tasks, [], query) == []
