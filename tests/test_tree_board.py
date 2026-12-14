"""`tp tree --all-projects`: one line per open milestone in every registered project.

The registry holds `home` (the cwd's store) with two milestones, one done, and `api` with a
focused milestone and an unfocused one, both open; `bare` has work but no milestones, and `gone`
is a path with no store.
"""

from pathlib import Path
from typing import Any

import pytest

from tests.helpers import OK_CMD, Runner


def _add(tp: Runner, *args: str) -> None:
    """Run `tp task add ARGS...` and insist it worked."""
    result = tp("add", *args)
    assert result.code == 0, result.err


@pytest.fixture
def estate(tp: Runner, tmp_path: Path) -> Path:
    """Register home, api, bare and gone; return the directory holding the others."""
    assert tp("init", "--register", "home", "--group", "services").code == 0
    _add(tp, "Launch", "--kind", "milestone")
    _add(tp, "Prepare", "--kind", "milestone", "--verify", OK_CMD)
    _add(tp, "Build", "--parent", "M-0001", "--verify", OK_CMD)
    _add(tp, "Plan", "--parent", "M-0002", "--verify", OK_CMD)
    tp("start", "T-0002")
    assert tp("done", "T-0002").code == 0
    assert tp("done", "M-0002").code == 0
    elsewhere = tmp_path / "elsewhere"
    for name, prefix in (("api", "B"), ("bare", "C")):
        root = elsewhere / name
        root.mkdir(parents=True)
        args = ["init", "--root", str(root), "--prefix", prefix, "--register", name]
        assert tp(*args, "--group", "trust").code == 0
    api = ("--project", "api")
    _add(tp, *api, "Rotate", "--kind", "milestone")
    _add(tp, *api, "Audit", "--kind", "milestone")
    _add(tp, *api, "Rotate keys", "--parent", "M-0001", "--verify", OK_CMD)
    assert tp(*api, "focus", "M-0001").code == 0
    _add(tp, "--project", "bare", "Loose", "--verify", OK_CMD)
    tp("projects", "add", "gone", str(elsewhere / "gone"))
    return elsewhere


def _rows(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the rows of `tp tree --all-projects --json`, keyed by project name."""
    return {row["name"]: row for row in data["projects"]}


def test_json_has_each_project_and_its_open_milestones(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("tree", "--all-projects", "--json")
    assert result.code == 0, result.err
    rows = _rows(result.data)
    assert list(rows) == ["api", "bare", "gone", "home"]
    home = rows["home"]["tree"]
    assert [m["id"] for m in home["milestones"]] == ["M-0001"]
    assert home["progress"]["milestones"] == {"done": 1, "total": 2}
    api = rows["api"]["tree"]["milestones"]
    assert [(m["id"], m["focus"]) for m in api] == [("M-0001", True), ("M-0002", False)]
    assert api[0]["progress"] == {"done": 0, "total": 1, "cancelled": 0, "parked": 0}
    assert api[0]["health"]["ready"] == 1
    assert "children" not in api[0]
    assert rows["gone"]["available"] is False


def test_done_brings_back_the_closed_milestones(tp: Runner, estate: Path) -> None:
    del estate
    home = _rows(tp("tree", "--all-projects", "--done", "--json").data)["home"]
    assert [m["id"] for m in home["tree"]["milestones"]] == ["M-0001", "M-0002"]


def test_focus_keeps_only_focused_milestones(tp: Runner, estate: Path) -> None:
    del estate
    rows = _rows(tp("tree", "--all-projects", "--focus", "--json").data)
    assert [m["id"] for m in rows["api"]["tree"]["milestones"]] == ["M-0001"]
    assert rows["home"]["tree"]["milestones"] == []


def test_group_and_sort_order_the_projects(tp: Runner, estate: Path) -> None:
    del estate
    trust = tp("tree", "--all-projects", "--group", "trust", "--json").data
    assert list(_rows(trust)) == ["api", "bare"]
    # home is 1 of 2 done; api 0 of 1; bare 0 of 1; gone cannot be read.
    ranked = tp("tree", "--all-projects", "--sort", "done", "--desc", "--json").data
    assert list(_rows(ranked)) == ["home", "api", "bare", "gone"]


def test_the_view_has_a_project_line_then_a_line_per_milestone(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("tree", "--all-projects").out.splitlines()
    assert lines[0].startswith("api ")
    assert lines[1].split()[:3] == ["M-0001", "░░░░░░░░", "0/1"]
    assert "Rotate" in lines[1]
    assert "★" in lines[1]
    assert lines[2].split()[0] == "M-0002"
    assert lines[3].startswith("bare ")
    assert lines[4].startswith("home ")
    assert lines[5].split()[0] == "M-0001"
    # The bars line up from one project to the next.
    assert lines[1].index("░") == lines[5].index("░")
    assert "without a plan: gone" in lines


def test_focus_names_the_projects_with_nothing_focused(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("tree", "--all-projects", "--focus").out.splitlines()
    assert lines[0].startswith("api ")
    assert not any(line.startswith("home ") for line in lines)
    assert "nothing focused: bare, home" in lines


@pytest.mark.parametrize("extra", [["M-0001"], ["--all"]])
def test_all_projects_refuses_one_milestone_or_expanding(
    tp: Runner, estate: Path, extra: list[str]
) -> None:
    del estate
    result = tp("tree", "--all-projects", *extra, "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_group_and_sort_need_all_projects(tp: Runner, estate: Path) -> None:
    del estate
    assert tp("tree", "--group", "trust", "--json").error["code"] == "E_USAGE"
    assert tp("tree", "--sort", "done", "--json").error["code"] == "E_USAGE"


def test_lines_hang_each_projects_milestones_off_it(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("tree", "--all-projects", "--lines").out.splitlines()
    assert lines[1].startswith("├─ M-0001 ")
    assert lines[2].startswith("└─ M-0002 ")
    ascii_lines = tp("--icons", "ascii", "tree", "--all-projects", "--lines").out.splitlines()
    assert ascii_lines[2].startswith("`- M-0002 ")


def test_tree_lines_variable_draws_lines_and_no_lines_overrides_it(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    monkeypatch.setenv("TP_TREE_LINES", "1")
    assert tp("tree", "--all-projects").out.splitlines()[1].startswith("├─ M-0001 ")
    plain = tp("tree", "--all-projects", "--no-lines").out.splitlines()
    assert plain[1].startswith("  M-0001 ")
    # The global flag still works after the command, and on one project's tree.
    monkeypatch.delenv("TP_TREE_LINES")
    assert tp("tree", "--lines").out.splitlines()[1].startswith("├─ M-0001 ")
