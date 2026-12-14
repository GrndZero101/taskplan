"""`tp store renumber ID`: a task moves to the next free id, and every reference in the store follows."""

import json
from pathlib import Path

import pytest

from taskplan.docs import DocStore
from taskplan.models import Task
from taskplan.store import Store
from tests.gitrepo import commit_all, git, give_git_identity, hide_git_config, init_repo, needs_git
from tests.helpers import OK_CMD, Runner


def _tasks(root: Path) -> dict[str, Task]:
    """Return every task in the store under `root`, by id."""
    return {task.id: task for task in Store.at(root).load_tasks()}


def _git_store(tp: Runner, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `repo` a git repository on `main` holding a committed, empty store; cd into it."""
    repo.mkdir()
    monkeypatch.chdir(repo)
    init_repo(repo)
    assert tp("init").code == 0
    commit_all(repo, "chore: start the plan")


def _add(tp: Runner, *titles: str) -> list[str]:
    """Add a task per title to the store in the working directory; return their ids."""
    ids: list[str] = []
    for title in titles:
        result = tp("--json", "add", title)
        assert result.code == 0, result.err
        ids.append(result.data["id"])
    return ids


def _set_mark(repo: Path, number: int) -> None:
    """Set the clone's mark for the store at the top of `repo` to `T-<number>`."""
    data = {"version": 1, "stores": {".plan/": {"T": number}}}
    mark = repo / ".git" / "taskplan" / "ids.json"
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps(data), encoding="utf-8")


def _event_lines(root: Path) -> list[str]:
    """Return the lines of the store's event log."""
    return (root / ".plan" / "events.jsonl").read_text(encoding="utf-8").splitlines()


def test_renumber_moves_the_task_to_the_next_free_id(tp: Runner, store_root: Path) -> None:
    """The task leaves its id for the one after the highest of its prefix."""
    assert tp("add", "First").code == 0
    assert tp("add", "Second").code == 0

    data = tp("renumber", "T-0001", "--json").data

    assert data["id"] == "T-0003"
    assert data["was"] == "T-0001"
    assert data["title"] == "First"
    assert data["status"] == "todo"
    tasks = _tasks(store_root)
    assert sorted(tasks) == ["T-0002", "T-0003"]
    assert tasks["T-0003"].title == "First"


def test_human_line_names_old_and_new_and_quiet_prints_the_new_id(
    tp: Runner, store_root: Path
) -> None:
    """A person reads both ids; `--quiet` gives a script the new one alone."""
    assert store_root.is_dir()
    assert tp("add", "First").code == 0
    assert tp("add", "Second").code == 0

    human = tp("renumber", "T-0001")
    quiet = tp("renumber", "T-0002", "--quiet")

    assert human.code == 0
    assert "T-0001" in human.out
    assert "T-0003" in human.out
    assert quiet.out == "T-0004\n"


def test_unknown_id_is_not_found(tp: Runner, store_root: Path) -> None:
    """An id that names nothing is refused, and nothing is written."""
    assert tp("add", "First").code == 0
    before = (store_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8")

    result = tp("renumber", "T-0042", "--json")

    assert result.code == 4
    assert result.error["code"] == "E_NOT_FOUND"
    assert (store_root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8") == before


def test_a_milestone_takes_its_children_with_it(tp: Runner, store_root: Path) -> None:
    """Each child's parent names the milestone's new id, and `tp store check` still passes."""
    assert tp("add", "Ship it", "--kind", "milestone").code == 0
    assert tp("add", "Build", "--parent", "M-0001").code == 0
    assert tp("add", "Test", "--parent", "M-0001").code == 0
    assert tp("add", "Elsewhere").code == 0

    data = tp("renumber", "M-0001", "--json").data

    assert data["id"] == "M-0002"
    assert data["rewritten"] == ["T-0001", "T-0002"]
    tasks = _tasks(store_root)
    assert tasks["T-0001"].parent == "M-0002"
    assert tasks["T-0002"].parent == "M-0002"
    assert tasks["T-0003"].parent is None
    assert tp("check").code == 0


def test_a_task_others_depend_on_keeps_its_dependents(tp: Runner, store_root: Path) -> None:
    """Every `depends_on` naming the old id names the new one, in the same place."""
    assert tp("add", "Base").code == 0
    assert tp("add", "Other").code == 0
    assert tp("add", "Needs both", "--dep", "T-0002", "--dep", "T-0001").code == 0

    data = tp("renumber", "T-0001", "--json").data

    assert data["id"] == "T-0004"
    assert data["rewritten"] == ["T-0003"]
    assert _tasks(store_root)["T-0003"].depends_on == ["T-0002", "T-0004"]
    assert tp("check").code == 0


def test_a_replacement_names_the_new_id(tp: Runner, store_root: Path) -> None:
    """A cancelled task's `replaced_by` follows the task its work moved to."""
    assert tp("add", "Old way").code == 0
    assert tp("add", "New way").code == 0
    cancel = tp("cancel", "T-0001", "--reason", "superseded", "--replaced-by", "T-0002")
    assert cancel.code == 0, cancel.err

    data = tp("renumber", "T-0002", "--json").data

    assert data["rewritten"] == ["T-0001"]
    assert _tasks(store_root)["T-0001"].replaced_by == [data["id"]]
    assert tp("check").code == 0


def test_a_parked_task_remembers_the_milestone_under_its_new_id(
    tp: Runner, store_root: Path
) -> None:
    """A parked task's origin is a reference too: unparking returns it to the renumbered one."""
    assert tp("add", "Ship it", "--kind", "milestone").code == 0
    assert tp("add", "Later", "--parent", "M-0001").code == 0
    assert tp("park", "T-0001", "--reason", "not now").code == 0

    new_id = tp("renumber", "M-0001", "--quiet").out.strip()

    parked = _tasks(store_root)["T-0001"].parked
    assert parked is not None
    assert parked.from_parent == new_id
    assert tp("check").code == 0
    assert tp("unpark", "T-0001").code == 0
    assert _tasks(store_root)["T-0001"].parent == new_id


def test_the_task_history_follows_it(tp: Runner, store_root: Path) -> None:
    """`tp store log --task NEW` shows the whole history; the old id has none left."""
    assert store_root.is_dir()
    assert tp("add", "First").code == 0
    assert tp("add", "Second").code == 0
    assert tp("start", "T-0001").code == 0

    data = tp("renumber", "T-0001", "--json").data

    assert data["events"] == 2
    events = tp("log", "--task", "T-0003", "--json").data
    assert [event["action"] for event in events] == ["add", "start", "renumber"]
    assert events[0]["after"]["id"] == "T-0003"
    assert events[-1]["before"]["id"] == "T-0001"
    assert tp("log", "--task", "T-0001", "--json").data == []


def test_other_event_lines_are_left_byte_for_byte(tp: Runner, store_root: Path) -> None:
    """Only the renumbered task's lines change; the rest stay as written, for the merge driver."""
    assert tp("add", "First").code == 0
    assert tp("add", "Second").code == 0
    before = _event_lines(store_root)

    assert tp("renumber", "T-0001").code == 0

    after = _event_lines(store_root)
    assert after[1] == before[1]
    assert json.loads(after[0])["target"] == "T-0003"
    assert len(after) == len(before) + 1


def test_a_note_records_the_old_id(tp: Runner, store_root: Path) -> None:
    """The note is how a reader connects commit trailers that still name the old id."""
    assert tp("add", "First").code == 0
    assert tp("add", "Second").code == 0

    assert tp("renumber", "T-0001").code == 0

    notes = _tasks(store_root)["T-0003"].notes
    assert notes[-1].text.startswith("renumbered from T-0001")


def test_a_linked_doc_names_the_new_id(tp: Runner, store_root: Path) -> None:
    """A doc's `tasks` list is a reference into the store too."""
    assert tp("doc", "new", "Spec", "--kind", "spec").code == 0
    assert tp("add", "First", "--doc", "D-0001").code == 0
    assert tp("add", "Second", "--doc", "D-0001").code == 0

    data = tp("renumber", "T-0001", "--json").data

    assert data["docs"] == ["D-0001"]
    doc = DocStore(store_root / ".plan" / "docs").get("D-0001").doc
    assert doc.tasks == ["T-0003", "T-0002"]
    assert tp("check").code == 0


def test_local_verify_output_moves_with_the_task(tp: Runner, store_root: Path) -> None:
    """In `local` mode the output file is named by the task's id, so it is renamed too."""
    config = store_root / ".plan" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text + 'verify_output = "local"\n', encoding="utf-8")
    assert tp("add", "First", "--verify", OK_CMD).code == 0
    assert tp("add", "Second").code == 0
    assert tp("verify", "T-0001").code == 0

    assert tp("renumber", "T-0001").code == 0

    result = _tasks(store_root)["T-0003"].last_verify
    assert result is not None
    assert result.output_file == ".plan/.verify/T-0003.txt"
    assert (store_root / ".plan" / ".verify" / "T-0003.txt").is_file()
    assert not (store_root / ".plan" / ".verify" / "T-0001.txt").exists()


def test_a_registered_store_warns_about_waits_elsewhere(tp: Runner, tmp_path: Path) -> None:
    """Another project's `waits_on` cannot be rewritten from here, so the output says so."""
    assert tp("init", "--register", "home").code == 0
    assert tp("add", "First").code == 0

    data = tp("renumber", "T-0001", "--json").data
    human = tp("renumber", "T-0002")

    assert (tmp_path / ".plan").is_dir()
    assert len(data["warnings"]) == 1
    assert "home:T-0001" in data["warnings"][0]
    assert "home:T-0002" in data["warnings"][0]
    assert "home:T-0002" in human.out


@needs_git
def test_the_new_id_is_free_on_a_branch_the_mark_never_saw(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other branch's ids came from elsewhere: the mark is raised past them before allocating."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    repo = tmp_path / "repo"
    _git_store(tp, repo, monkeypatch)
    git(repo, "branch", "incoming")
    assert _add(tp, "Ours", "Next", "After") == ["T-0001", "T-0002", "T-0003"]
    commit_all(repo, "chore(plan): add three")
    git(repo, "switch", "-q", "incoming")
    _set_mark(repo, 0)
    assert _add(tp, "Theirs") == ["T-0001"]

    data = tp("--json", "renumber", "T-0001").data

    assert data["id"] == "T-0004"
    assert sorted(_tasks(repo)) == ["T-0004"]


@needs_git
def test_the_new_id_is_free_on_a_remote_tracking_ref(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ids another clone pushed, fetched but on no local branch, are skipped too."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    remote = tmp_path / "remote"
    _git_store(tp, remote, monkeypatch)
    local = tmp_path / "local"
    git(tmp_path, "clone", "-q", str(remote), str(local))
    assert _add(tp, "Ours", "Next", "After") == ["T-0001", "T-0002", "T-0003"]
    commit_all(remote, "chore(plan): add three")
    monkeypatch.chdir(local)
    git(local, "fetch", "-q")
    assert _add(tp, "Theirs") == ["T-0001"]

    data = tp("--json", "renumber", "T-0001").data

    assert data["id"] == "T-0004"


@needs_git
def test_catching_up_never_lowers_the_mark(
    tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mark already past every id the clone holds stays where it is."""
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    repo = tmp_path / "repo"
    _git_store(tp, repo, monkeypatch)
    assert _add(tp, "One") == ["T-0001"]
    _set_mark(repo, 9)

    assert tp("--json", "renumber", "T-0001").data["id"] == "T-0010"


def test_an_unregistered_store_has_no_warning(tp: Runner, store_root: Path) -> None:
    """With no registered name, no other project can wait on the task."""
    assert store_root.is_dir()
    assert tp("add", "First").code == 0

    assert "warnings" not in tp("renumber", "T-0001", "--json").data


def test_the_acknowledgement_leaves_out_empty_members(tp: Runner, store_root: Path) -> None:
    """A task nothing links to has no docs or rewritten member; an event count of 0 stays.

    Emptying the log is the one way to reach a task with no events of its own.
    """
    assert store_root.is_dir()
    assert tp("add", "First").code == 0
    (store_root / ".plan" / "events.jsonl").write_text("", encoding="utf-8")

    data = tp("renumber", "T-0001", "--json").data
    assert "docs" not in data
    assert "rewritten" not in data
    assert "warnings" not in data
    assert data["events"] == 0
