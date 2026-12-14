"""`tp task brief`: a task with the doc sections its refs name, its docs and done dependencies."""

from pathlib import Path

from taskplan.budget import fit
from taskplan.sections import find_section
from tests.helpers import OK_CMD, Runner

DESIGN = """# Design

## One

First part.

### One.1

```text
# not a heading
```

Detail.

## Two

Second part.
"""
BLIND_HIDDEN = ("notes", "files", "last_verify", "commit", "branch", "approval", "attestations")


def _write(root: Path, relative: str, text: str) -> None:
    """Write a repository file."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _task_with(tp: Runner, *refs: str) -> None:
    """Add T-0001 with the given refs."""
    args = ["add", "Build it", "--verify", OK_CMD]
    for ref in refs:
        args.extend(["--ref", ref])
    assert tp(*args).code == 0


def test_a_section_runs_to_the_next_heading_of_its_level(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN)
    _task_with(tp, "docs/a.md#one")
    section = tp("--json", "brief", "T-0001").data["sections"][0]
    assert section["heading"] == "One"
    assert section["anchor"] == "one"
    assert "## One" in section["text"]
    assert "### One.1" in section["text"]
    assert "Detail." in section["text"]
    assert "## Two" not in section["text"]


def test_a_hash_line_in_a_code_fence_does_not_end_a_section() -> None:
    section = find_section(DESIGN, "one1")
    assert section is not None
    assert "# not a heading" in section.text
    assert "Detail." in section.text


def test_a_ref_without_an_anchor_brings_the_whole_file(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN)
    _task_with(tp, "docs/a.md")
    section = tp("--json", "brief", "T-0001").data["sections"][0]
    assert section["text"] == DESIGN
    assert section["anchor"] is None


def test_a_ref_to_another_file_is_only_named(tp: Runner, store_root: Path) -> None:
    _write(store_root, "src/x.py", "X = 1\n")
    _task_with(tp, "src/x.py")
    data = tp("--json", "brief", "T-0001").data
    assert data["also_read"] == ["src/x.py"]
    assert data["sections"] == []


def test_the_budget_cuts_with_a_marker_and_is_stable(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN * 5)
    _task_with(tp, "docs/a.md")
    first = tp("--json", "brief", "T-0001", "--max-chars", "200")
    section = first.data["sections"][0]
    assert section["cut_chars"] > 0
    assert f"[cut: {section['cut_chars']} characters; read docs/a.md]" in section["text"]
    assert tp("--json", "brief", "T-0001", "--max-chars", "200").out == first.out
    text = tp("--no-json", "brief", "T-0001", "--max-chars", "200").out
    assert text == tp("--no-json", "brief", "T-0001", "--max-chars", "200").out


def test_the_blind_brief_leaves_out_what_the_blind_view_does(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN)
    _task_with(tp, "docs/a.md#two")
    tp("start", "T-0001")
    tp("note", "T-0001", "builder reasoning")
    tp("edit", "T-0001", "--add-file", "src/x.py")
    data = tp("--json", "brief", "T-0001", "--blind").data
    for key in BLIND_HIDDEN:
        assert key not in data["task"]
        assert key not in data
    assert data["sections"][0]["heading"] == "Two"
    assert "builder reasoning" not in tp("--no-json", "brief", "T-0001", "--blind").out


def test_a_broken_ref_is_an_error_line_and_still_exits_0(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN)
    _task_with(tp, "docs/a.md#three", "docs/gone.md")
    result = tp("--json", "brief", "T-0001")
    assert result.code == 0
    messages = [problem["message"] for problem in result.data["problems"]]
    assert len(messages) == 2
    assert "ERROR `docs/gone.md`" in tp("--no-json", "brief", "T-0001").out


def test_docs_dependencies_and_the_parents_refs_are_included(tp: Runner, store_root: Path) -> None:
    _write(store_root, "docs/a.md", DESIGN)
    spec = store_root / "spec.md"
    spec.write_text("The spec body.\n", encoding="utf-8")
    tp("doc", "new", "Spec", "--kind", "spec", "--from-file", str(spec))
    tp("add", "Phase", "--kind", "milestone", "--ref", "docs/a.md#two", "--verify", OK_CMD)
    tp("add", "Before", "--verify", OK_CMD)
    tp("start", "T-0001")
    tp("done", "T-0001")
    tp("add", "Build", "--parent", "M-0001", "--dep", "T-0001", "--doc", "D-0001")
    tp("edit", "T-0002", "--verify", OK_CMD)
    plain = tp("--json", "brief", "T-0002").data
    assert plain["sections"] == []
    assert plain["docs"][0]["text"].strip() == "The spec body."
    assert plain["dependencies"] == [{"id": "T-0001", "title": "Before", "merged_in": []}]
    parent = tp("--json", "brief", "T-0002", "--with-parent").data
    assert [section["ref"] for section in parent["sections"]] == ["docs/a.md#two"]


def test_fit_cuts_the_longest_text_first_at_a_line_boundary() -> None:
    texts = ["short\n", "a line\n" * 10, "medium\nmedium\n"]
    fitted = fit(texts, ["s", "l", "m"], max_chars=40)
    assert fitted[0].cut_chars == 0
    assert fitted[2].cut_chars == 0
    assert fitted[1].cut_chars > 0
    assert fitted[1].text.endswith(f"[cut: {fitted[1].cut_chars} characters; read l]\n")
    kept = fitted[1].text.split("[cut:")[0]
    assert kept.endswith("\n")
    assert len(kept) + len(texts[0]) + len(texts[2]) <= 40
