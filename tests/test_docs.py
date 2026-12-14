"""M5: docs — new, list, show, link, status — and frontmatter parsing."""

from pathlib import Path

import pytest

from taskplan.docs import DocStore, parse_doc_file, slugify, split_frontmatter
from taskplan.errors import ErrorCode, TpError
from taskplan.models import DocKind
from tests.helpers import FixedClock, Runner


def test_new_creates_a_draft_with_frontmatter(tp: Runner, store_root: Path) -> None:
    result = tp("--json", "doc", "new", "Auth spec", "--kind", "spec")
    assert result.code == 0
    doc = result.data
    assert (doc["id"], doc["kind"], doc["status"]) == ("D-0001", "spec", "draft")
    assert doc["path"] == ".plan/docs/D-0001-auth-spec.md"
    text = (store_root / doc["path"]).read_text(encoding="utf-8")
    assert text.startswith("---\nid: D-0001\n")
    assert "# Auth spec" in text


def test_new_from_file_keeps_the_body_and_drops_its_frontmatter(
    tp: Runner, store_root: Path
) -> None:
    source = store_root / "draft.md"
    source.write_text("---\nauthor: someone\n---\n\n# Plan\n\nStep one.\n", encoding="utf-8")
    tp("doc", "new", "Plan", "--kind", "plan", "--from-file", str(source))
    shown = tp("--json", "doc", "show", "D-0001").data
    assert shown["body"].strip() == "# Plan\n\nStep one."
    assert "author" not in shown


def test_new_prints_id_and_path(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("doc", "new", "Notes").out.strip() == "D-0001 .plan/docs/D-0001-notes.md"


def test_list_filters_by_kind_and_status(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec", "--kind", "spec")
    tp("doc", "new", "Plan", "--kind", "plan")
    tp("doc", "status", "D-0002", "approved")
    assert [doc["id"] for doc in tp("--json", "doc", "list").data] == ["D-0001", "D-0002"]
    assert [doc["id"] for doc in tp("--json", "doc", "list", "--kind", "spec").data] == ["D-0001"]
    assert [doc["id"] for doc in tp("--json", "doc", "list", "--status", "approved").data] == [
        "D-0002"
    ]
    assert "Spec" in tp("doc", "list").out


def test_show_prints_frontmatter_and_body(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec")
    out = tp("doc", "show", "D-0001").out
    assert out.startswith("---\n")
    assert "title: Spec" in out


def test_link_goes_both_ways(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec", "--kind", "spec")
    tp("add", "A")
    tp("add", "B")
    result = tp("--json", "doc", "link", "D-0001", "T-0001", "T-0002")
    assert result.data["tasks"] == ["T-0001", "T-0002"]
    assert tp("--json", "show", "T-0002").data["docs"] == ["D-0001"]
    again = tp("--json", "doc", "link", "D-0001", "T-0001")
    assert again.data["tasks"] == ["T-0001", "T-0002"]


def test_add_with_doc_links_both_ways(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec")
    tp("add", "A", "--doc", "D-0001")
    assert tp("--json", "doc", "show", "D-0001").data["tasks"] == ["T-0001"]


def test_link_to_a_missing_task_changes_nothing(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec")
    result = tp("--json", "doc", "link", "D-0001", "T-404")
    assert result.code == 4
    assert tp("--json", "doc", "show", "D-0001").data["tasks"] == []


def test_status_changes_and_is_logged(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("doc", "new", "Spec")
    assert tp("--json", "doc", "status", "D-0001", "approved").data["status"] == "approved"
    events = tp("--json", "log", "--task", "D-0001").data
    assert [event["action"] for event in events] == ["doc.new", "doc.status"]


@pytest.mark.parametrize(
    "command", [("doc", "show", "D-404"), ("doc", "status", "D-404", "approved")]
)
def test_a_missing_doc_is_exit_4(tp: Runner, store_root: Path, command: tuple[str, ...]) -> None:
    del store_root
    result = tp("--json", *command)
    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"


def test_an_invalid_kind_is_a_usage_error(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("doc", "new", "X", "--kind", "essay").code == 1


def test_split_frontmatter() -> None:
    assert split_frontmatter("no frontmatter\n") == ({}, "no frontmatter\n")
    assert split_frontmatter("---\na: 1\n---\n\nbody\n") == ({"a": 1}, "body\n")
    assert split_frontmatter("---\r\na: 1\r\n---\r\nbody\r\n") == ({"a": 1}, "body\n")
    with pytest.raises(ValueError, match="never closed"):
        split_frontmatter("---\na: 1\n")
    with pytest.raises(TypeError, match="mapping"):
        split_frontmatter("---\n- a\n---\n")


def test_a_broken_doc_file_is_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "D-0001-x.md"
    path.write_text("---\nid: D-0001\n---\nbody\n", encoding="utf-8")
    with pytest.raises(TpError) as raised:
        parse_doc_file(path)
    assert raised.value.code is ErrorCode.E_CORRUPT


def test_doc_store_round_trips_unknown_frontmatter(tmp_path: Path) -> None:
    docs = DocStore(tmp_path)
    created = docs.create("Title", DocKind.adr, "Body", now=FixedClock())
    text = created.path.read_text(encoding="utf-8").replace("tasks: []", "tasks: []\nreviewer: sam")
    created.path.write_text(text, encoding="utf-8")
    docs.link("D-0001", ["T-0001"], now=FixedClock())
    reread = docs.get("D-0001")
    assert reread.doc.model_dump()["reviewer"] == "sam"
    assert reread.doc.tasks == ["T-0001"]
    assert reread.body.strip() == "Body"


def test_slugify() -> None:
    assert slugify("Auth Spec: v2!") == "auth-spec-v2"
    assert slugify("!!!") == "doc"
    assert len(slugify("x" * 200)) <= 48
