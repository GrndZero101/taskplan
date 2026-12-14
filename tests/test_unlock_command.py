"""`tp plan unlock ID`: the chain between a target and done, across the registered projects.

`home` (the cwd's store) holds T-0001 waiting on `api:M-0001`. `api` is a git repository on
`main` whose committed plan is empty; M-0001 and its human child exist only in its working tree,
so the wait is on a task `main` does not hold yet.
"""

from pathlib import Path

import pytest

from tests.helpers import OK_CMD, Runner, unlock_estate


@pytest.fixture
def estate(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Register `home` and `api`, with M-0001 in api's working tree only; return api's root."""
    return unlock_estate(tp, tmp_path, monkeypatch)


def _by_id(node: dict, node_id: str) -> dict:
    """Return the node with `node_id` in the nested JSON tree."""
    if node["id"] == node_id:
        return node
    for child in node["children"]:
        found = _by_id(child, node_id)
        if found:
            return found
    return {}


def test_unlock_json_follows_the_wait(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("unlock", "T-0001", "--json")
    assert result.code == 0, result.err
    root = result.data["root"]
    assert root["id"] == "home:T-0001"
    milestone = _by_id(root, "api:M-0001")
    assert milestone["not_on_main"] is True
    assert milestone["label"] == "waiting"
    human = milestone["children"][0]
    assert human["label"] == "you"


def test_unlock_qualified_id_from_another_project(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("unlock", "api:M-0001", "--json")
    assert result.code == 0, result.err
    assert result.data["root"]["id"] == "api:M-0001"


def test_unlock_human_output_has_summary_and_tree(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("unlock", "T-0001").out.splitlines()
    assert lines[0].startswith("left:")
    assert "1 you" in lines[0]
    later = [line for line in lines[1:] if "api:M-0001" in line]
    assert later
    assert "(not on main yet)" in later[0]


def test_unlock_unknown_id_exits_4(tp: Runner, estate: Path) -> None:
    del estate
    assert tp("unlock", "T-0404").code == 4


def test_unlock_shows_an_unreadable_project_never_drops_it(
    tp: Runner, estate: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    assert tp("projects", "add", "gone", str(tmp_path / "gone")).code == 0
    assert tp("add", "Needs gone", "--verify", OK_CMD).code == 0
    config = Path.cwd() / ".plan" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'visibility = "private"\n', encoding="utf-8"
    )
    assert tp("edit", "T-0002", "--add-wait", "gone:T-0001").code == 0
    data = tp("unlock", "T-0002", "--json").data
    assert data["root"]["children"][0]["label"] == "unreadable"
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("unlock", "T-0002").out.splitlines()
    assert "can't read" in lines[0]
    assert "gone:T-0001  can't read" in lines[2]


def test_a_narrow_tree_cuts_the_title_not_the_id_or_label(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    assert tp("edit", "T-0001", "--title", "A very long title " * 6).code == 0
    monkeypatch.setenv("COLUMNS", "60")
    lines = tp("unlock", "T-0001").out.splitlines()
    root = lines[1]
    assert "home:T-0001" in root
    assert root.rstrip().endswith("waiting")
    assert "…" in root
    child = next(line for line in lines if "api:M-0001" in line)
    assert "waiting (not on main yet)" in child
