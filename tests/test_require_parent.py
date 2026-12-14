"""`require_parent` in add, edit, import and check: new orphans refused, `--inbox`, warnings."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from tests.helpers import Runner


def _mode(root: Path, mode: str) -> None:
    """Set the project's `require_parent` to `mode`."""
    config = root / ".plan" / "config.toml"
    lines = [
        line
        for line in config.read_text(encoding="utf-8").splitlines()
        if not line.startswith("require_parent")
    ]
    lines.append(f'require_parent = "{mode}"')
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _bulk(path: Path, items: Sequence[Mapping[str, object]]) -> Path:
    """Write `items` as a JSON bulk file and return it."""
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def test_new_refuses_add_without_parent_and_lists_milestones(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Core", "--kind", "milestone").code == 0
    _mode(store_root, "new")
    refused = tp("--json", "add", "x")
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    assert refused.error["details"]["milestones"] == [{"id": "M-0001", "title": "Core"}]
    assert "--inbox" in refused.error["details"]["hint"]


def test_inbox_files_under_a_created_inbox_then_reuses_it(tp: Runner, store_root: Path) -> None:
    _mode(store_root, "new")
    first = tp("--json", "add", "X", "--inbox").data
    second = tp("--json", "add", "Y", "--inbox").data
    assert first["parent"] == second["parent"]
    inbox = tp("--json", "show", first["parent"]).data
    assert inbox["tags"] == ["inbox"]
    assert inbox["kind"] == "milestone"


@pytest.mark.usefixtures("store_root")
def test_inbox_with_parent_is_a_usage_error(tp: Runner) -> None:
    assert tp("add", "Core", "--kind", "milestone").code == 0
    refused = tp("--json", "add", "X", "--inbox", "--parent", "M-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"


@pytest.mark.usefixtures("store_root")
def test_inbox_works_with_the_setting_off(tp: Runner) -> None:
    added = tp("--json", "add", "X", "--inbox").data
    assert added["parent"] == "M-0001"


def test_a_bulk_file_with_an_orphan_creates_nothing_not_even_the_inbox(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    _mode(store_root, "new")
    path = _bulk(tmp_path / "bulk.json", [{"title": "a", "inbox": True}, {"title": "b"}])
    assert tp("add", "--from-file", str(path)).code == 1
    assert tp("--json", "list").data == []


@pytest.mark.usefixtures("store_root")
def test_a_bulk_item_with_inbox_and_parent_is_invalid(tp: Runner, tmp_path: Path) -> None:
    path = _bulk(tmp_path / "bulk.json", [{"title": "a", "inbox": True, "parent": "M-0001"}])
    refused = tp("--json", "add", "--from-file", str(path))
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"


def test_a_bulk_item_may_name_a_milestone_key_in_the_file(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    _mode(store_root, "new")
    items = [
        {"title": "Core", "kind": "milestone", "key": "core"},
        {"title": "a", "parent": "core"},
        {"title": "b", "inbox": True},
    ]
    path = _bulk(tmp_path / "bulk.json", items)
    created = tp("--json", "add", "--from-file", str(path)).data["created"]
    by_title = {task["title"]: task for task in created}
    assert by_title["a"]["parent"] == by_title["Core"]["id"]
    assert by_title["b"]["parent"] not in {None, by_title["Core"]["id"]}


def test_no_parent_is_refused_but_other_edits_of_an_orphan_pass(
    tp: Runner, store_root: Path
) -> None:
    assert tp("add", "one").code == 0
    assert tp("add", "Core", "--kind", "milestone").code == 0
    assert tp("edit", "T-0001", "--parent", "M-0001").code == 0
    _mode(store_root, "new")
    refused = tp("--json", "edit", "T-0001", "--no-parent")
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    _mode(store_root, "off")
    assert tp("add", "two").code == 0
    _mode(store_root, "new")
    assert tp("edit", "T-0002", "--title", "y").code == 0


def test_import_sends_loose_items_to_one_inbox(
    tp: Runner, store_root: Path, tmp_path: Path
) -> None:
    _mode(store_root, "new")
    plan = tmp_path / "plan.md"
    plan.write_text("- [ ] one\n- [ ] two\n", encoding="utf-8")
    assert tp("import", "markdown", str(plan)).code == 0
    tasks = tp("--json", "list").data
    parents = {task["parent"] for task in tasks if task["kind"] == "task"}
    assert len(parents) == 1
    assert None not in parents


def test_check_warns_orphans_without_failing(tp: Runner, store_root: Path) -> None:
    assert tp("add", "loose").code == 0
    _mode(store_root, "new")
    checked = tp("--json", "check")
    assert checked.code == 0
    assert [warning["code"] for warning in checked.data["warnings"]] == ["orphan"]


def test_import_reports_the_inbox_it_created(tp: Runner, store_root: Path, tmp_path: Path) -> None:
    _mode(store_root, "new")
    plan = tmp_path / "plan.md"
    plan.write_text("- [ ] one\n", encoding="utf-8")
    imported = tp("--json", "import", "markdown", str(plan))
    assert [(task["title"], task["kind"]) for task in imported.data] == [
        ("Inbox", "milestone"),
        ("one", "task"),
    ]
    human = tp("--no-json", "import", "markdown", str(plan))
    assert "imported 1 tasks" in human.out


def test_edit_parent_with_no_parent_is_a_usage_error_not_a_refusal(
    tp: Runner, store_root: Path
) -> None:
    assert tp("add", "Core", "--kind", "milestone").code == 0
    assert tp("add", "x", "--parent", "M-0001").code == 0
    _mode(store_root, "all")
    refused = tp("--json", "edit", "T-0001", "--parent", "M-0001", "--no-parent")
    assert refused.code == 1
    assert refused.error["code"] == "E_USAGE"
    assert "not both" in refused.error["message"]


def test_a_checkpoint_gating_a_milestone_is_placed_under_new(tp: Runner, store_root: Path) -> None:
    assert tp("add", "Core", "--kind", "milestone").code == 0
    _mode(store_root, "new")
    added = tp("--json", "add", "Review", "--kind", "checkpoint", "--dep", "M-0001")
    assert added.code == 0
    assert tp("--json", "edit", "C-0001", "--no-parent").code == 0


def test_a_child_cannot_depend_on_its_own_parent(tp: Runner, store_root: Path) -> None:
    assert store_root.exists()
    assert tp("add", "Core", "--kind", "milestone").code == 0
    refused = tp("--json", "add", "X", "--parent", "M-0001", "--dep", "M-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_VALIDATION"
    assert "both the parent and a dependency" in refused.error["message"]


def test_a_checkpoint_without_a_milestone_dep_is_still_an_orphan(
    tp: Runner, store_root: Path
) -> None:
    assert tp("add", "x").code == 0
    assert tp("add", "Review", "--kind", "checkpoint", "--dep", "T-0001").code == 0
    _mode(store_root, "all")
    refused = tp("--json", "next")
    assert refused.code == 1
    assert refused.error["code"] == "E_UNRECONCILED"
    assert refused.error["details"]["orphans"] == ["C-0001", "T-0001"]
