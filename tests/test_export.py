"""M6: markdown export (golden files), its filters and determinism, and one-way import.

The scenario store is built through the library with a fixed clock, so every timestamp in the
output is known. Golden files live in `tests/golden/`; regenerate them after an intended change
with `UPDATE_GOLDEN=1 uv run pytest tests/test_export.py` and review the diff.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taskplan import lifecycle
from taskplan.config import PROJECT_FIELDS
from taskplan.creating import NewTask, Prefixes, add_tasks
from taskplan.docs import DocStore
from taskplan.exporting import export_all, render_template, template_context
from taskplan.gate import DoneRequest, GatePolicy, GateTools, complete
from taskplan.importer import parse_plan
from taskplan.init_store import init_store
from taskplan.models import DocKind, DocStatus, Kind, Status, Task, VerifyResult
from taskplan.render.markdown import (
    ExportOptions,
    NotesMode,
    board_markdown,
    doc_markdown,
    plan_markdown,
    task_markdown,
)
from taskplan.render.mdtext import code_span, demote_headings, fenced
from taskplan.store import Store
from tests.helpers import FixedClock, Runner

GOLDEN = Path(__file__).parent / "golden"
EXPORTED_AT = datetime(2026, 11, 21, 5, 0, tzinfo=UTC)
SPEC_BODY = "# Auth spec\n\nUsers sign in with OAuth.\n\n## Scope\n\n- Sessions\n- Token refresh\n\n```text\n# not a heading\n```\n"
ACTOR = "tester"

SCENARIO = [
    NewTask(key="auth", title="Auth", kind=Kind.milestone, verify="uv run pytest -q"),
    NewTask(
        key="session",
        title="Session model",
        parent="auth",
        verify="uv run pytest tests/test_session.py -q",
        acceptance=["sessions expire after 24h", "a session id is opaque"],
        docs=["D-0001"],
        priority=1,
    ),
    NewTask(
        key="oauth",
        title="OAuth callback",
        parent="auth",
        depends_on=["session"],
        verify="uv run pytest tests/test_oauth.py",
    ),
    NewTask(key="refresh", title="Token refresh", parent="auth", depends_on=["oauth"]),
    NewTask(
        title="Write README", kind=Kind.chore, meta={"owner": "sam", "points": 2}, tags=["docs"]
    ),
    NewTask(title="Old idea"),
    NewTask(key="billing", title="Billing", kind=Kind.milestone),
    NewTask(
        title="Invoices",
        parent="billing",
        depends_on=["oauth"],
        description="Generate PDFs.\n\n# Format\n\nA4.",
    ),
]


def _fake_run(command: str, **kwargs: object) -> VerifyResult:
    """Stand in for `run_verify`: always passes, at a fixed time."""
    del command, kwargs
    return VerifyResult(
        ts=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        exit_code=0,
        duration_s=1.5,
        output_tail="3 passed\n",
    )


def build_scenario(root: Path) -> Store:
    """Create the scenario store under `root` with a fixed clock."""
    init_store(root, None, PROJECT_FIELDS)
    store = Store.at(root)
    clock = FixedClock()
    docs = DocStore(store.paths.docs)
    with store.transaction(ACTOR, clock) as tx:
        docs.create("Auth spec", DocKind.spec, SPEC_BODY, now=clock)
        docs.set_status("D-0001", DocStatus.approved, now=clock)
        docs.create("Billing notes", DocKind.note, "Draft only.", now=clock)
        add_tasks(tx, SCENARIO, Prefixes(), docs, clock)
        lifecycle.start(tx, "T-0001", now=clock)
    tools = GateTools(run=_fake_run, now=clock, environ={})
    complete(store, ACTOR, DoneRequest("T-0001", commit="a1b2c3d4e5f6a7b8"), GatePolicy(), tools)
    with store.transaction(ACTOR, clock) as tx:
        lifecycle.start(tx, "T-0002", now=clock)
        for text in (
            "read the provider docs",
            "callback route added",
            "state param validated",
            "tests written",
        ):
            lifecycle.add_note(tx, "T-0002", text, now=clock)
        lifecycle.block(tx, "T-0003", "waiting on T-0002", now=clock)
        lifecycle.cancel(tx, "T-0005", "superseded by T-0002", now=clock)
    return store


@pytest.fixture
def scenario(tmp_path: Path) -> tuple[dict[str, Task], Store]:
    store = build_scenario(tmp_path / "taskplan")
    return {task.id: task for task in store.load_tasks()}, store


def assert_golden(name: str, text: str) -> None:
    """Compare `text` with `tests/golden/<name>`, or write it when UPDATE_GOLDEN is set."""
    path = GOLDEN / name
    if os.environ.get("UPDATE_GOLDEN") or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    assert text == path.read_text(encoding="utf-8")


OPTIONS = ExportOptions(project="taskplan")


def test_board(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, _ = scenario
    assert_golden("board.md", board_markdown(tasks, OPTIONS))


def test_board_with_timestamp_meta_and_all_notes(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, _ = scenario
    options = ExportOptions(
        project="taskplan", exported_at=EXPORTED_AT, include_meta=True, notes=NotesMode.all
    )
    assert_golden("board-full.md", board_markdown(tasks, options))


def test_board_status_filter(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, _ = scenario
    options = ExportOptions(
        project="taskplan", statuses=(Status.todo, Status.doing), notes=NotesMode.none
    )
    text = board_markdown(tasks, options)
    assert_golden("board-open.md", text)
    assert "T-0001" not in text
    assert "## Blockers" not in text


def test_task(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, store = scenario
    titles = {doc.doc.id: doc.doc.title for doc in DocStore(store.paths.docs).all()}
    assert_golden("task-T-0001.md", task_markdown(tasks["T-0001"], tasks, OPTIONS, titles))
    assert_golden("task-T-0002.md", task_markdown(tasks["T-0002"], tasks, OPTIONS, titles))
    options = ExportOptions(include_meta=True)
    assert_golden("task-T-0005.md", task_markdown(tasks["T-0005"], tasks, options, titles))


def test_doc_with_tasks(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, store = scenario
    doc_file = DocStore(store.paths.docs).get("D-0001")
    assert_golden("doc-D-0001.md", doc_markdown(doc_file, tasks, OPTIONS, with_tasks=True))
    assert "Linked tasks" not in doc_markdown(doc_file, tasks, OPTIONS)


def test_plan(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, store = scenario
    docs = DocStore(store.paths.docs).all()
    text = plan_markdown(docs, tasks, ExportOptions(project="taskplan", exported_at=EXPORTED_AT))
    assert_golden("plan.md", text)
    assert "Billing notes" not in text, "only approved docs go in the plan"


def test_export_all(scenario: tuple[dict[str, Task], Store], tmp_path: Path) -> None:
    tasks, store = scenario
    out = tmp_path / "out"
    written = export_all(out, tasks, DocStore(store.paths.docs).all(), OPTIONS)
    paths = sorted(item.path for item in written)
    assert "index.md" in paths
    assert "tasks/T-0006.md" in paths
    assert "docs/D-0002.md" in paths
    assert_golden("all-index.txt", (out / "index.md").read_text(encoding="utf-8"))


def test_re_export_is_identical(scenario: tuple[dict[str, Task], Store]) -> None:
    tasks, store = scenario
    docs = DocStore(store.paths.docs).all()
    assert plan_markdown(docs, tasks, OPTIONS) == plan_markdown(docs, tasks, OPTIONS)


def test_template(scenario: tuple[dict[str, Task], Store], tmp_path: Path) -> None:
    tasks, store = scenario
    template = tmp_path / "t.md.j2"
    template.write_text(
        "# {{ project }}\n{% for t in tasks %}- {{ t.id }} {{ t.status }}\n{% endfor %}",
        encoding="utf-8",
    )
    context = template_context(tasks, DocStore(store.paths.docs).all(), OPTIONS)
    text = render_template(template, context)
    assert text.startswith("# taskplan\n- M-0001 todo\n")
    assert "- T-0001 done\n" in text


def test_markdown_primitives() -> None:
    assert code_span("a`b") == "``a`b``"
    assert code_span("`x") == "`` `x ``"
    assert fenced("has ``` inside")[0] == "````"
    assert demote_headings("# A\n```\n# code\n```\n## B", 1) == "## A\n```\n# code\n```\n### B"


# --- through the CLI ----------------------------------------------------------------------------


def test_cli_export_is_deterministic_without_a_timestamp(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "M", "--kind", "milestone")
    tp("add", "A", "--parent", "M-0001")
    first = tp("export", "board", "--no-timestamp").out
    assert first == tp("export", "board", "--no-timestamp").out
    assert "## M-0001 M (0/1)" in first
    assert "Exported" in tp("export", "board").out


def test_cli_export_writes_a_file(tp: Runner, store_root: Path) -> None:
    tp("add", "A")
    result = tp("--json", "export", "plan", "-o", str(store_root / "PLAN.md"))
    assert result.code == 0
    assert (store_root / "PLAN.md").read_text(encoding="utf-8").startswith("# Plan — ")


def test_cli_export_json_carries_the_markdown(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "A")
    data = tp("--json", "export", "task", "T-0001").data
    assert data["target"] == "task:T-0001"
    assert data["markdown"].startswith("# T-0001 A")


def test_cli_export_doc_and_all(tp: Runner, store_root: Path) -> None:
    tp("doc", "new", "Spec", "--kind", "spec")
    tp("add", "A", "--doc", "D-0001")
    assert "- [ ] T-0001 A" in tp("export", "doc", "D-0001", "--with-tasks").out
    result = tp("--json", "export", "all", "--dir", str(store_root / "site"))
    assert {item["kind"] for item in result.data["files"]} == {"board", "task", "doc", "index"}
    assert tp("--json", "export", "task", "T-404").code == 4


def test_cli_export_template(tp: Runner, store_root: Path) -> None:
    template = store_root / "t.j2"
    template.write_text("{{ tasks | length }} tasks\n", encoding="utf-8")
    tp("add", "A")
    assert tp("export", "board", "--template", str(template)).out == "1 tasks\n"


# --- import -------------------------------------------------------------------------------------

HAND_WRITTEN = """# My plan

- [ ] Loose task

## Auth

- [x] T-0002 Session model
- [ ] OAuth callback
  - [ ] handles the state param
  - [ ] rejects replays

## Done milestone

- [x] Everything here

```markdown
- [ ] not a task, inside a fence
## not a heading
```
"""


def test_parse_plan_reads_sections_items_and_criteria() -> None:
    sections = parse_plan(HAND_WRITTEN)
    assert [section.title for section in sections] == [None, "Auth", "Done milestone"]
    auth = sections[1]
    assert [(item.title, item.checked) for item in auth.items] == [
        ("Session model", True),
        ("OAuth callback", False),
    ]
    assert auth.items[1].acceptance == ["handles the state param", "rejects replays"]


def test_import_markdown(tp: Runner, store_root: Path) -> None:
    plan = store_root / "PLAN.md"
    plan.write_text(HAND_WRITTEN, encoding="utf-8")
    result = tp("--json", "import", "markdown", str(plan))
    assert result.code == 0
    created = {task["id"]: task for task in result.data}
    assert created["T-0001"]["parent"] is None
    assert created["M-0001"]["title"] == "Auth"
    assert created["T-0002"]["status"] == "done"
    assert "imported" in created["T-0002"]["tags"]
    assert created["T-0003"]["acceptance"] == ["handles the state param", "rejects replays"]
    assert created["M-0002"]["status"] == "done"
    assert created["M-0001"]["status"] == "todo"
    assert tp("check").code == 0


def test_import_needs_checklist_items(tp: Runner, store_root: Path) -> None:
    plan = store_root / "empty.md"
    plan.write_text("# Nothing\n\nprose only\n", encoding="utf-8")
    assert tp("--json", "import", "markdown", str(plan)).error["code"] == "E_VALIDATION"
    assert tp("--json", "import", "markdown", str(store_root / "missing.md")).code == 1
