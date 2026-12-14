"""Refs from a task to the repository's own files, and `tp store check` resolving them."""

import json
from pathlib import Path

import pytest

from taskplan.refs import github_slug, heading_slugs
from tests.helpers import Runner

DESIGN = """# Design

## FIFO matching

Text.

## FIFO matching

### `tp next` and **ready** tasks

Setext heading
--------------

```markdown
## Not a heading
```

<a id="explicit-anchor"></a>
"""


@pytest.fixture
def docs(store_root: Path) -> Path:
    """Return the repo root, with `docs/design.md` written in it."""
    (store_root / "docs").mkdir()
    (store_root / "docs" / "design.md").write_text(DESIGN, encoding="utf-8")
    return store_root


def _stored(root: Path, task_id: str) -> dict[str, object]:
    for line in (root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["id"] == task_id:
            return record
    msg = f"{task_id} not in the store"
    raise AssertionError(msg)


def test_add_stores_a_ref(tp: Runner, store_root: Path) -> None:
    result = tp("--json", "--full", "add", "x", "--ref", "docs/a.md#b", "--verify", "true")
    assert result.code == 0
    assert result.data["refs"] == ["docs/a.md#b"]
    assert _stored(store_root, "T-0001")["refs"] == ["docs/a.md#b"]


def test_a_backslash_ref_is_stored_with_slashes(tp: Runner, store_root: Path) -> None:
    tp("add", "x", "--ref", "docs\\a.md", "--ref", "./docs/b.md#")
    assert _stored(store_root, "T-0001")["refs"] == ["docs/a.md", "docs/b.md"]


def test_a_task_without_refs_stores_no_refs_key(tp: Runner, store_root: Path) -> None:
    tp("add", "x")
    assert "refs" not in _stored(store_root, "T-0001")


def test_a_ref_with_no_path_is_refused(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "add", "x", "--ref", "#anchor")
    assert result.code == 1
    assert result.error["code"] == "E_VALIDATION"


def test_edit_adds_and_removes_refs(tp: Runner, store_root: Path) -> None:
    tp("add", "x", "--ref", "docs/a.md")
    result = tp("--json", "edit", "T-0001", "--add-ref", "docs\\b.md#c", "--rm-ref", "./docs/a.md")
    assert result.code == 0
    assert _stored(store_root, "T-0001")["refs"] == ["docs/b.md#c"]
    assert tp("--json", "edit", "T-0001", "--rm-ref", "#").error["code"] == "E_USAGE"


def test_from_file_reads_refs(tp: Runner, store_root: Path) -> None:
    spec = store_root / "tasks.yaml"
    spec.write_text("tasks:\n  - title: x\n    refs: [docs/a.md#b]\n", encoding="utf-8")
    assert tp("add", "--from-file", str(spec)).code == 0
    assert _stored(store_root, "T-0001")["refs"] == ["docs/a.md#b"]


def test_check_passes_when_every_ref_resolves(tp: Runner, docs: Path) -> None:
    del docs
    refs = [
        "docs/design.md",
        "docs/design.md#fifo-matching",
        "docs/design.md#fifo-matching-1",
        "docs/design.md#tp-next-and-ready-tasks",
        "docs/design.md#setext-heading",
        "docs/design.md#explicit-anchor",
        "docs",
    ]
    args: list[str] = []
    for ref in refs:
        args.extend(["--ref", ref])
    tp("add", "x", *args)
    result = tp("--json", "check")
    assert result.code == 0, result.out


@pytest.mark.parametrize(
    ("ref", "code"),
    [
        ("docs/missing.md", "ref-missing"),
        ("../outside.md", "ref-outside"),
        ("docs/../../outside.md", "ref-outside"),
        ("docs/design.md#no-such-heading", "ref-anchor"),
        ("docs/design.md#not-a-heading", "ref-anchor"),
    ],
)
def test_check_reports_a_ref_that_does_not_resolve(
    tp: Runner, docs: Path, ref: str, code: str
) -> None:
    del docs
    tp("add", "x", "--ref", ref)
    result = tp("--json", "check")
    assert result.code == 1
    problems = result.error["details"]["problems"]
    assert [(problem["code"], problem["target"]) for problem in problems] == [(code, "T-0001")]


def test_show_export_and_brief_list_refs(tp: Runner, docs: Path) -> None:
    del docs
    tp("add", "x", "--ref", "docs/design.md#fifo-matching")
    assert tp("--json", "show", "T-0001").data["refs"] == ["docs/design.md#fifo-matching"]
    assert "docs/design.md#fifo-matching" in tp("--no-json", "show", "T-0001").out
    exported = tp("export", "task", "T-0001", "--no-timestamp").out
    assert "## References\n\n- `docs/design.md#fifo-matching`" in exported
    tp("start", "T-0001")
    assert "Read: `docs/design.md#fifo-matching`" in tp("hook", "session-start").out


def test_github_slugs() -> None:
    assert github_slug("Hello, World!") == "hello-world"
    assert github_slug("04 Calculations: FIFO") == "04-calculations-fifo"
    assert github_slug("snake_case and-dash") == "snake_case-and-dash"
    assert heading_slugs("# A\n# A\n# A\n") == {"a", "a-1", "a-2"}
    assert heading_slugs("# [Link text](http://x) here #\n") == {"link-text-here"}
