"""Checkpoints required after sensitive work: `checkpoint_after_tags` and `auto_checkpoint`."""

import json
from pathlib import Path

import pytest

from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git, write
from tests.helpers import OK_CMD, Runner

PLAN = {
    "tasks": [
        {"key": "m1", "title": "Phase one", "kind": "milestone", "verify": OK_CMD},
        {"key": "core", "title": "Core", "parent": "m1", "tags": ["calc"], "verify": OK_CMD},
    ]
}
TAG_RULE = '\n[[path_rules]]\nglob = "src/core/**"\naction = "tag"\ntag = "calc"\n'


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config."""
    hide_git_config(monkeypatch, tmp_path)


def _configure(root: Path, text: str) -> None:
    """Prepend `text` to the store's config file, before any table."""
    config = root / ".plan" / "config.toml"
    config.write_text(text + config.read_text(encoding="utf-8"), encoding="utf-8")


def _plan_file(root: Path) -> str:
    """Write the two-task plan to a JSON file; return its path."""
    path = root / "plan.json"
    path.write_text(json.dumps(PLAN), encoding="utf-8")
    return str(path)


def test_check_reports_a_milestone_with_sensitive_work_and_no_checkpoint(
    tp: Runner, store_root: Path
) -> None:
    _configure(store_root, 'checkpoint_after_tags = ["calc"]\n')
    tp("add", "--from-file", _plan_file(store_root))
    result = tp("--json", "check")
    assert result.code == 1
    problem = result.error["details"]["problems"][0]
    assert (problem["code"], problem["target"]) == ("missing-checkpoint", "M-0001")
    tp("add", "Review phase one", "--kind", "checkpoint", "--dep", "M-0001")
    assert tp("--json", "check").code == 0


def test_a_loose_sensitive_task_needs_its_own_checkpoint(tp: Runner, store_root: Path) -> None:
    _configure(store_root, 'checkpoint_after_tags = ["calc"]\n')
    tp("add", "Core", "--tag", "calc", "--verify", OK_CMD)
    problems = tp("--json", "check").error["details"]["problems"]
    assert [(item["code"], item["target"]) for item in problems] == [
        ("missing-checkpoint", "T-0001")
    ]


def test_a_bulk_add_warns_and_still_succeeds(tp: Runner, store_root: Path) -> None:
    _configure(store_root, 'checkpoint_after_tags = ["calc"]\n')
    result = tp("--json", "add", "--from-file", _plan_file(store_root))
    assert result.code == 0
    assert result.data["warnings"][0]["code"] == "missing-checkpoint"
    human = tp("--no-json", "add", "--from-file", _plan_file(store_root))
    assert human.code == 0
    assert "missing-checkpoint" in human.err


def test_without_the_setting_nothing_is_reported(tp: Runner, store_root: Path) -> None:
    result = tp("--json", "add", "--from-file", _plan_file(store_root))
    assert "warnings" not in result.data
    assert tp("--json", "check").code == 0


@pytest.fixture
def sensitive_repo(tp: Runner, tmp_path: Path) -> Path:
    """Return a repo on branch `work`: M-0001 with T-0001, and M-0002 after it with T-0002."""
    init_repo(tmp_path)
    assert tp("init").code == 0
    tp("add", "Phase one", "--kind", "milestone", "--verify", OK_CMD)
    tp("add", "Core", "--parent", "M-0001", "--verify", OK_CMD)
    tp("add", "Phase two", "--kind", "milestone", "--dep", "M-0001", "--verify", OK_CMD)
    tp("add", "Later", "--parent", "M-0002", "--verify", OK_CMD)
    write(tmp_path, "src/core/x.py", "X = 1\n")
    commit_all(tmp_path, "chore: base")
    git(tmp_path, "switch", "-q", "-c", "work")
    tp("start", "T-0001")
    write(tmp_path, "src/core/x.py", "X = 2\n")
    return tmp_path


@needs_git
def test_done_adds_the_checkpoint_the_new_tag_needs(tp: Runner, sensitive_repo: Path) -> None:
    _configure(sensitive_repo, 'checkpoint_after_tags = ["calc"]\nauto_checkpoint = true\n')
    with (sensitive_repo / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(TAG_RULE)
    done = tp("--json", "done", "T-0001")
    assert done.data["implied_tags"] == ["calc"]
    assert done.data["added_checkpoint"] == "C-0001"
    # The repository tracks `.plan/` and `done` was not asked to commit it, hence the second.
    assert [item["code"] for item in done.data["warnings"]] == ["no-steps", "plan-uncommitted"]
    checkpoint = tp("--json", "show", "C-0001").data
    assert checkpoint["kind"] == "checkpoint"
    assert checkpoint["depends_on"] == ["M-0001"]
    assert checkpoint["title"] == "Review Phase one: work tagged calc"
    assert tp("--json", "done", "M-0001").code == 0
    later = tp("--json", "show", "M-0002").data
    assert later["depends_on"] == ["M-0001", "C-0001"]
    assert later["waiting_on"] == ["C-0001"]
    assert tp("--json", "check").code == 0


@needs_git
def test_without_auto_checkpoint_done_warns(tp: Runner, sensitive_repo: Path) -> None:
    _configure(sensitive_repo, 'checkpoint_after_tags = ["calc"]\n')
    with (sensitive_repo / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(TAG_RULE)
    done = tp("--json", "done", "T-0001")
    assert done.code == 0
    assert "added_checkpoint" not in done.data
    assert done.data["warnings"][0]["code"] == "missing-checkpoint"
    assert tp("--json", "list", "--kind", "checkpoint").data == []


@needs_git
def test_an_auto_checkpoint_does_not_trip_the_reconcile_guard(
    tp: Runner, sensitive_repo: Path
) -> None:
    _configure(sensitive_repo, 'checkpoint_after_tags = ["calc"]\nauto_checkpoint = true\n')
    with (sensitive_repo / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(TAG_RULE)
    assert tp("--json", "done", "T-0001").data["added_checkpoint"] == "C-0001"
    config = sensitive_repo / ".plan" / "config.toml"
    config.write_text(
        'require_parent = "all"\n' + config.read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert tp("--json", "done", "M-0001").code == 0
    assert tp("--json", "next").data["id"] == "T-0002"
