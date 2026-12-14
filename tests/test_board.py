"""The board across projects: `tp status --all-projects` and `tp task list --all-projects`.

The registry holds `home` (the cwd's store) and `api` in group `services`, `keys` in group
`trust`, `gone` (a path that does not exist) in `trust`, and `broken`, whose config names a
setting no `tp` knows. The last two must show as rows with their error, never fail the board.
"""

import io
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from taskplan.config import Icons
from taskplan.progress import Count, Focus, Progress, totals_of
from taskplan.render.board import status_view
from tests.helpers import OK_CMD, Runner


def _store(tp: Runner, root: Path, name: str, group: str, prefix: str) -> Path:
    """Create a store at `root` with id prefix `prefix`, registered as `name` in `group`."""
    root.mkdir(parents=True, exist_ok=True)
    args = ["init", "--root", str(root), "--prefix", prefix, "--register", name, "--group", group]
    assert tp(*args).code == 0
    return root


@pytest.fixture
def estate(tp: Runner, tmp_path: Path) -> Path:
    """Register four projects and a missing one; return the directory holding them."""
    assert tp("init", "--register", "home", "--group", "services").code == 0
    tp("add", "Home task", "--verify", OK_CMD)
    tp("add", "Home second", "--verify", OK_CMD)
    tp("start", "T-0001")
    elsewhere = tmp_path / "elsewhere"
    _store(tp, elsewhere / "api", "api", "services", "B")
    tp("--project", "api", "add", "Api task", "--verify", OK_CMD)
    _store(tp, elsewhere / "keys", "keys", "trust", "K")
    tp("--project", "keys", "add", "Rotate keys", "--verify", OK_CMD)
    tp("projects", "add", "gone", str(elsewhere / "gone"), "--group", "trust")
    broken = _store(tp, elsewhere / "broken", "broken", "misc", "X")
    config = broken / ".plan" / "config.toml"
    config.write_text(config.read_text(encoding="utf-8") + 'colour = "red"\n', encoding="utf-8")
    return elsewhere


def _line(lines: list[str], start: str) -> str:
    """Return the one table line starting with `start`."""
    found = [line for line in lines if line.startswith(start)]
    assert len(found) == 1, lines
    return found[0]


def _rows(result_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the status rows of `tp status --all-projects --json`, keyed by project name."""
    return {row["name"]: row for row in result_data["projects"]}


# tp status --all-projects


def test_status_json_splits_open_work_by_who_holds_it(tp: Runner, estate: Path) -> None:
    del estate
    # home: T-0001 doing (agent), T-0002 ready (made held below)
    config = Path.cwd() / ".plan" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'visibility = "private"\n', encoding="utf-8"
    )
    assert tp("edit", "T-0002", "--add-wait", "gone:T-0001").code == 0  # held
    assert tp("add", "Mine", "--owner", "human").code == 0  # T-0003 yours
    assert tp("add", "Decide").code == 0  # T-0004
    assert tp("ask", "T-0004", "what to pick?").code == 0
    assert tp("block", "T-0004", "--needs-decision", "--reason", "pick").code == 0  # yours
    assert tp("add", "Gone soon").code == 0  # T-0005
    assert tp("add", "After it", "--dep", "T-0005").code == 0  # T-0006
    assert tp("cancel", "T-0005", "--reason", "dropped").code == 0  # T-0006 stuck
    assert tp("add", "Walled").code == 0  # T-0007
    assert tp("block", "T-0007", "--reason", "no creds").code == 0  # blocked
    home = _rows(tp("status", "--all-projects", "--json").data)["home"]["status"]
    assert (home["yours"], home["agents"], home["blocked_or_stuck"], home["held"]) == (2, 1, 2, 1)
    # The keys scripts already read keep their meaning.
    assert home["blocked"] == 2
    assert home["waiting"] == 1
    assert home["doing"] == ["T-0001"]


def test_status_table_shows_who_holds_the_work(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "120")
    lines = tp("status", "--all-projects").out.splitlines()
    assert lines[0].split()[6:] == ["You", "Agents", "Blocked", "Held"]
    assert _line(lines, "home").split()[-4:] == ["0", "2", "0", "0"]


def test_status_has_a_row_per_project(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("status", "--all-projects", "--json")
    assert result.code == 0, result.err
    rows = _rows(result.data)
    assert list(rows) == ["api", "broken", "gone", "home", "keys"]
    home = rows["home"]["status"]
    assert home["doing"] == ["T-0001"]
    assert home["ready"] == 1
    assert home["counts"]["todo"] == 1
    assert rows["api"]["status"]["next"] == "B-0001"


def test_an_unreadable_project_is_a_row_with_its_error(tp: Runner, estate: Path) -> None:
    del estate
    rows = _rows(tp("status", "--all-projects", "--json").data)
    assert rows["gone"]["available"] is False
    assert rows["gone"]["error"]["code"] == "E_PROJECT_UNAVAILABLE"
    assert rows["broken"]["available"] is False
    assert rows["broken"]["error"]["code"] == "E_VALIDATION"
    assert "colour" in rows["broken"]["error"]["message"]


@pytest.mark.parametrize(
    ("groups", "names"),
    [
        (["--group", "trust"], ["gone", "keys"]),
        (["--group", "trust,services"], ["api", "gone", "home", "keys"]),
        (["--group", "trust", "--group", "misc"], ["broken", "gone", "keys"]),
    ],
)
def test_status_filters_by_group(
    tp: Runner, estate: Path, groups: list[str], names: list[str]
) -> None:
    del estate
    result = tp("status", "--all-projects", *groups, "--json")
    assert list(_rows(result.data)) == names


def test_the_board_works_outside_any_store(
    tp: Runner,
    estate: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del estate
    monkeypatch.chdir(tmp_path_factory.mktemp("no-store-here"))
    result = tp("status", "--all-projects", "--json")
    assert result.code == 0, result.err
    assert "home" in _rows(result.data)


def test_a_task_waiting_on_an_unreadable_project_counts_as_waiting(
    tp: Runner, estate: Path
) -> None:
    del estate
    config = Path.cwd() / ".plan" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text + 'visibility = "private"\n', encoding="utf-8")
    assert tp("edit", "T-0002", "--add-wait", "gone:T-0001").code == 0
    home = _rows(tp("status", "--all-projects", "--json").data)["home"]["status"]
    assert home["waiting"] == 1
    assert home["ready"] == 0


def test_status_rows_carry_progress_and_data_totals_sums_them(tp: Runner, estate: Path) -> None:
    del estate
    assert tp("done", "T-0001").code == 0
    assert tp("add", "Phase one", "--kind", "milestone").code == 0
    data = tp("status", "--all-projects", "--json").data
    home = _rows(data)["home"]["status"]["progress"]
    assert (home["done"], home["total"], home["percent"], home["focus"]) == (1, 2, 50, None)
    assert home["milestones"] == {"done": 0, "total": 1}
    # home 1 of 2, api 0 of 1, keys 0 of 1; gone and broken cannot be read and count nothing.
    assert data["totals"] == {
        "done": 1,
        "total": 4,
        "left": 3,
        "percent": 25,
        "milestones": {"done": 0, "total": 1},
        "checkpoints": {"done": 0, "total": 0},
        "behind_owner": 0,
    }


def test_status_table_shows_percent_per_project_and_a_total_row(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    assert tp("done", "T-0001").code == 0
    assert tp("add", "Phase one", "--kind", "milestone").code == 0
    lines = tp("status", "--all-projects").out.splitlines()
    header = ["Project", "Group", "Done", "Left", "Milestones", "Focus"]
    assert lines[0].split()[:6] == header
    assert "Tasks" not in lines[0]
    # 100 columns leave room for each Milestones cell's percent, with its pie.
    assert _line(lines, "home").split()[3:9] == ["50%", "1", "0/1", "○", "0%", "-"]
    assert _line(lines, "api").split()[5] == "-"
    assert _line(lines, "all projects").split()[3:8] == ["25%", "3", "0/1", "○", "0%"]
    # A broken project keeps its row, and why goes under the table, where it can wrap.
    assert "unreadable" in _line(lines, "broken ")
    assert _line(lines, "broken: ").startswith("broken: invalid configuration")
    # One with no store is not broken, only untracked: one line, no row.
    assert _line(lines, "without a plan") == "without a plan: gone"
    assert not any(line.startswith("gone ") for line in lines)


def test_status_board_counts_tasks_and_checkpoints_under_the_table(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    lines = tp("status", "--all-projects").out.splitlines()
    total = lines.index(_line(lines, "all projects"))
    # Nothing is the owner's, so the line has no part for them.
    assert lines[total + 1] == "Tasks 0/4 (0%)   Checkpoints 0/0"
    assert lines[total + 2].startswith("without a plan")


def test_status_board_says_how_much_work_is_behind_the_owner(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "100")
    assert tp("add", "Sign off", "--kind", "checkpoint").code == 0
    assert tp("edit", "T-0002", "--add-dep", "C-0001").code == 0
    data = tp("--json", "status", "--all-projects").data
    assert data["totals"]["behind_owner"] == 1
    assert data["totals"]["checkpoints"] == {"done": 0, "total": 1}
    lines = tp("status", "--all-projects").out.splitlines()
    assert _line(lines, "Tasks ") == (
        "Tasks 0/4 (0%)   Checkpoints 0/1 (0%)   Yours 1 now · holding 1 of 5 left (20%)"
    )


def test_status_table_in_80_columns_keeps_rows_whole_and_names_uncut(
    tp: Runner, estate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del estate
    monkeypatch.setenv("COLUMNS", "80")
    assert tp("add", "Phase one", "--kind", "milestone").code == 0
    lines = tp("status", "--all-projects").out.splitlines()
    # No room for the milestone percent: the cell is the count alone.
    assert _line(lines, "home").split()[5] == "0/1"
    assert "○" not in _line(lines, "home")
    table = lines[: lines.index(_line(lines, "all projects")) + 1]
    assert all(len(line) <= 80 for line in table)
    assert [line.split()[0] for line in table[1:-1]] == ["api", "broken", "home", "keys"]
    assert table[-1].startswith("all projects ")


# tp task list --all-projects


def test_list_qualifies_every_id(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("list", "--all-projects", "--json")
    assert result.code == 0, result.err
    ids = [task["id"] for task in result.data["tasks"]]
    assert ids == ["api:B-0001", "home:T-0001", "home:T-0002", "keys:K-0001"]
    assert result.data["tasks"][0]["project"] == "api"
    unavailable = {row["name"] for row in result.data["unavailable"]}
    assert unavailable == {"broken", "gone"}


def test_list_applies_the_usual_filters_per_project(tp: Runner, estate: Path) -> None:
    del estate
    ready = tp("list", "--all-projects", "--ready", "--json").data["tasks"]
    assert [task["id"] for task in ready] == ["api:B-0001", "home:T-0002", "keys:K-0001"]
    doing = tp("list", "--all-projects", "--status", "doing", "--json").data["tasks"]
    assert [task["id"] for task in doing] == ["home:T-0001"]
    trust = tp("list", "--all-projects", "--group", "trust", "--json").data["tasks"]
    assert [task["id"] for task in trust] == ["keys:K-0001"]
    limited = tp("list", "--all-projects", "--limit", "2", "--json").data["tasks"]
    assert len(limited) == 2


def test_list_fail_empty_across_projects(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("list", "--all-projects", "--status", "cancelled", "--fail-empty", "--json")
    assert result.code == 3
    assert result.error["code"] == "E_EMPTY"


def test_list_human_output_shows_qualified_ids(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("list", "--all-projects")
    assert result.code == 0
    assert "keys:K-0001" in result.out
    assert "gone cannot be read" in result.err


# Flags


def test_group_needs_all_projects(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("status", "--group", "trust", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


def test_all_projects_takes_no_project(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("--project", "api", "list", "--all-projects", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"


# Alignment inside cells


def _row(name: str, milestones: Count, focus: int | None) -> dict[str, Any]:
    """Return a readable board row with `milestones` and, when given, a focus percent."""
    focused = None if focus is None else Focus(["M-0001"], focus, 100, 100 - focus, focus)
    progress = Progress(
        done=1, total=2, left=1, percent=50, cancelled=0, milestones=milestones, focus=focused
    )
    status = {
        "progress": progress,
        "yours": 0,
        "agents": 0,
        "blocked_or_stuck": 0,
        "held": 0,
    }
    return {"name": name, "group": "g", "available": True, "status": status}


def test_fractions_pies_and_percents_each_sit_in_one_column() -> None:
    rows = [
        _row("aa", Count(done=1, total=11), focus=5),
        _row("bb", Count(done=1, total=8), focus=None),
        _row("cc", Count(done=1, total=1), focus=100),
    ]
    totals = totals_of([row["status"]["progress"] for row in rows])
    console = Console(width=200, file=io.StringIO(), record=True)
    console.print(status_view(rows, totals, Icons.unicode, console))
    lines = console.export_text().splitlines()[1:5]
    # Fractions are right-justified, so the pie after each sits in one column.
    pies = {line.index(pie) for line, pie in zip(lines, "◔◔●◔", strict=True)}
    assert len(pies) == 1, lines
    # Focus: the percent's pie sits in one column too.
    focus_pies = {_line(lines, name).rindex(pie) for name, pie in (("aa", "◔"), ("cc", "●"))}
    assert len(focus_pies) == 1, lines


# Sorting


def test_status_sorts_by_percent_done_both_ways(tp: Runner, estate: Path) -> None:
    del estate
    assert tp("done", "T-0001").code == 0  # home: 1 of 2; api and keys: 0 of 1
    ascending = _rows(tp("status", "--all-projects", "--sort", "done", "--json").data)
    assert list(ascending) == ["api", "keys", "home", "broken", "gone"]
    descending = tp("status", "--all-projects", "--sort", "done", "--desc", "--json").data
    assert list(_rows(descending)) == ["home", "api", "keys", "broken", "gone"]
    table = tp("status", "--all-projects", "--sort", "done", "--desc").out.splitlines()
    assert [line.split()[0] for line in table[1:4]] == ["home", "api", "keys"]


def test_sort_needs_all_projects(tp: Runner, estate: Path) -> None:
    del estate
    result = tp("status", "--sort", "done", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_USAGE"
