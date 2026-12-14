"""`tp plan reconcile --apply FILE`: one transaction, every bad line listed, nothing half-applied."""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from tests.gitrepo import (
    commit_all,
    git,
    give_git_identity,
    hide_git_config,
    init_repo,
    needs_git,
)
from tests.helpers import Runner


def _moves(path: Path, body: Mapping[str, object]) -> Path:
    """Write `body` as the moves file (JSON, which YAML reads) and return it."""
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _seed(tp: Runner) -> None:
    """Add milestone M-0001 and orphans T-0001, T-0002, T-0003."""
    assert tp("add", "Core", "--kind", "milestone").code == 0
    for title in ("One", "Two", "Three"):
        assert tp("add", title).code == 0


def test_apply_creates_milestones_moves_items_and_notes_them(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    path = _moves(
        tmp_path / "moves.json",
        {
            "milestones": [{"key": "docs", "title": "Docs", "verify": "python -c pass"}],
            "moves": {"T-0001": "M-0001", "T-0002": "docs", "T-0003": "inbox"},
        },
    )
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.code == 0
    assert result.data["remaining"] == []
    assert [task["title"] for task in result.data["created"]] == ["Docs"]
    new_id = result.data["created"][0]["id"]
    assert tp("--json", "show", "T-0001").data["parent"] == "M-0001"
    assert tp("--json", "show", "T-0002").data["parent"] == new_id
    inbox = tp("--json", "show", "T-0003").data["parent"]
    assert tp("--json", "show", inbox).data["tags"] == ["inbox"]
    assert (
        tp("--json", "show", "T-0001").data["notes"][-1]["text"] == "moved to M-0001 by reconcile"
    )
    assert tp("--json", "show", "T-0002").data["notes"][-1]["text"] == (
        f"moved to {new_id} by reconcile"
    )


def test_every_bad_line_is_listed_and_nothing_changes(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    assert tp("start", "T-0002").code == 0
    assert tp("done", "T-0002", "--skip-verify", "--reason", "test", "--force-start").code == 0
    before = tp("--json", "list").out
    path = _moves(
        tmp_path / "moves.json",
        {
            "milestones": [{"key": "new", "title": "Fresh"}],
            "moves": {
                "T-0099": "M-0001",
                "M-0001": "M-0001",
                "T-0002": "M-0001",
                "T-0001": "M-0042",
                "T-0003": "T-0001",
            },
        },
    )
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.code == 1
    assert result.error["code"] == "E_VALIDATION"
    assert len(result.error["details"]["errors"]) == 5
    assert tp("--json", "list").out == before


def test_an_empty_file_is_a_usage_error(tp: Runner, store_root: Path, tmp_path: Path) -> None:
    assert store_root.exists()
    path = _moves(tmp_path / "moves.json", {})
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.error["code"] == "E_USAGE"
    assert "nothing to apply" in result.error["message"]


def test_an_unreadable_or_invalid_file_is_a_usage_error(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    missing = tp("--json", "reconcile", "--apply", str(tmp_path / "nope.json"))
    assert missing.error["code"] == "E_USAGE"
    assert "nope.json" in missing.error["message"]
    bad = _moves(tmp_path / "bad.json", {"moves": {}, "surprise": 1})
    invalid = tp("--json", "reconcile", "--apply", str(bad))
    assert invalid.error["code"] == "E_USAGE"
    assert "surprise" in invalid.error["message"]


def test_a_parented_item_can_be_re_sorted(tp: Runner, store_root: Path, tmp_path: Path) -> None:
    assert store_root.exists()
    _seed(tp)
    assert tp("add", "Other", "--kind", "milestone").code == 0
    assert tp("edit", "T-0001", "--parent", "M-0001").code == 0
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "M-0002"}})
    assert tp("reconcile", "--apply", str(path)).code == 0
    assert tp("--json", "show", "T-0001").data["parent"] == "M-0002"


def test_commit_plan_needs_apply(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    pending = tp("--json", "reconcile", "--commit-plan")
    assert pending.code == 1
    assert pending.error["code"] == "E_USAGE"


@needs_git
def test_commit_plan_commits_the_plan_alone(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    init_repo(repo)
    assert tp("init").code == 0
    _seed(tp)
    commit_all(repo, "chore: plan")
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "M-0001"}})
    result = tp("--json", "reconcile", "--apply", str(path), "--commit-plan")
    assert result.code == 0
    sha = result.data["plan_commit"]
    assert git(repo, "log", "-1", "--format=%s", sha) == (
        "chore(plan): reconcile orphans into milestones"
    )
    changed = git(repo, "show", "--name-only", "--format=", sha).splitlines()
    assert changed
    assert all(name.startswith(".plan/") for name in changed)


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("inbox", 'key "inbox" is reserved as a target'),
        ("parked", 'key "parked" is reserved as a target'),
        ("M-0001", 'key "M-0001" is an existing id; pick another'),
        ("T-0001", 'key "T-0001" is an existing id; pick another'),
    ],
)
def test_a_key_that_shadows_a_real_target_is_refused(
    tp: Runner, store_root: Path, tmp_path: Path, key: str, message: str
) -> None:
    assert store_root.exists()
    _seed(tp)
    path = _moves(
        tmp_path / "moves.json",
        {
            "milestones": [{"key": key, "title": "Docs", "verify": "python -c pass"}],
            "moves": {"T-0001": key},
        },
    )
    refused = tp("--json", "reconcile", "--apply", str(path))
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    assert any(message in line for line in refused.error["details"]["errors"])
    assert [task["id"] for task in tp("--json", "list").data] == [
        "M-0001",
        "T-0001",
        "T-0002",
        "T-0003",
    ]
    # Lean output omits a null parent.
    assert tp("--json", "show", "T-0001").data.get("parent") is None


def test_dry_run_reports_the_moves_and_writes_nothing(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    assert tp("doc", "new", "Spec", "--kind", "spec").code == 0
    doc_path = next((store_root / ".plan" / "docs").glob("D-0001*.md"))
    doc_before = doc_path.read_text(encoding="utf-8")
    before = tp("--json", "list").out
    path = _moves(
        tmp_path / "moves.json",
        {
            "milestones": [{"key": "docs", "title": "Docs", "docs": ["D-0001"]}],
            "moves": {"T-0001": "M-0001", "T-0002": "docs", "T-0003": "inbox"},
        },
    )
    result = tp("--json", "reconcile", "--apply", str(path), "--dry-run")
    assert result.code == 0
    assert result.data["dry_run"] is True
    assert [task["title"] for task in result.data["created"]] == ["Docs"]
    assert [move["id"] for move in result.data["moves"]] == ["T-0001", "T-0002", "T-0003"]
    assert result.data["remaining"] == []
    assert tp("--json", "list").out == before
    assert doc_path.read_text(encoding="utf-8") == doc_before
    human = tp("reconcile", "--apply", str(path), "--dry-run")
    assert "dry run" in human.out


def test_dry_run_lists_every_bad_line_like_apply(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0099": "M-0001", "T-0001": "M-0042"}})
    result = tp("--json", "reconcile", "--apply", str(path), "--dry-run")
    assert result.error["code"] == "E_VALIDATION"
    assert len(result.error["details"]["errors"]) == 2


def test_dry_run_needs_apply_and_refuses_commit_plan(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    alone = tp("--json", "reconcile", "--dry-run")
    assert alone.error["code"] == "E_USAGE"
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "M-0001"}})
    both = tp("--json", "reconcile", "--apply", str(path), "--dry-run", "--commit-plan")
    assert both.error["code"] == "E_USAGE"


def test_a_move_to_parked_parks_the_orphan(tp: Runner, store_root: Path, tmp_path: Path) -> None:
    assert store_root.exists()
    _seed(tp)
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "parked", "T-0002": "M-0001"}})
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.code == 0
    parked = tp("--json", "show", "T-0001").data
    assert parked["parked"]["reason"] == "parked during reconcile"
    assert tp("--json", "show", parked["parent"]).data["tags"] == ["parked"]


def test_parking_an_orphan_with_open_dependents_refuses_the_apply(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    assert tp("edit", "T-0002", "--add-dep", "T-0001").code == 0
    before = tp("--json", "list").out
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "parked", "T-0003": "M-0001"}})
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.code == 1
    assert any("T-0002 depend" in line for line in result.error["details"]["errors"])
    assert tp("--json", "list").out == before


def test_an_orphan_parked_with_its_dependents_in_one_file(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    assert tp("edit", "T-0002", "--add-dep", "T-0001").code == 0
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": "parked", "T-0002": "parked"}})
    assert tp("--json", "reconcile", "--apply", str(path)).code == 0
    assert tp("--json", "list", "--parked").data[0]["id"] == "T-0001"
    assert len(tp("--json", "list", "--parked").data) == 2


def test_the_parked_milestone_is_no_target_of_its_own(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    assert store_root.exists()
    _seed(tp)
    holding = tp("--json", "add", "Idea", "--park").data["parent"]
    path = _moves(tmp_path / "moves.json", {"moves": {"T-0001": holding}})
    result = tp("--json", "reconcile", "--apply", str(path))
    assert result.code == 1
    assert "move it to parked instead" in result.error["details"]["errors"][0]
    sheet = tp("--json", "reconcile").data
    assert holding not in [entry["id"] for entry in sheet["milestones"]]
