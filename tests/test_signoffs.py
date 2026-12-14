"""Sign-offs: the roles a tagged task needs before `tp task done` closes it, recorded by `tp task attest`.

The repository tracks `.plan/`, as a project committing its plan does, so a test can tell a commit
changing only the store from one changing the work. Actors are set through `TP_ACTOR`, as a
workflow script sets them for each role.
"""

from pathlib import Path

import pytest

from tests.gitrepo import commit_all, git, hide_git_config, init_repo, needs_git, write
from tests.helpers import BAD_CMD, OK_CMD, Runner

RULES = """
[[signoff_rules]]
tag = "calc"
roles = ["rederive", "review"]
"""


@pytest.fixture(autouse=True)
def _no_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's git config."""
    hide_git_config(monkeypatch, tmp_path)


@pytest.fixture
def act(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Return the monkeypatch used to switch `TP_ACTOR` between calls."""
    return monkeypatch


def _as(act: pytest.MonkeyPatch, actor: str) -> None:
    """Make the next `tp` calls run as `actor`."""
    act.setenv("TP_ACTOR", actor)


@pytest.fixture
def repo(tp: Runner, tmp_path: Path, act: pytest.MonkeyPatch) -> Path:
    """Return a repository with sign-off rules and a doing task T-0001 tagged calc, by `builder`."""
    init_repo(tmp_path)
    assert tp("init").code == 0
    with (tmp_path / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(RULES)
    write(tmp_path, "src/x.py", "X = 1\n")
    _as(act, "builder")
    assert tp("add", "Core step", "--tag", "calc", "--verify", OK_CMD).code == 0
    assert tp("start", "T-0001").code == 0
    commit_all(tmp_path, "feat: the work")
    return tmp_path


def _attest(tp: Runner, act: pytest.MonkeyPatch, actor: str, role: str, result: str) -> int:
    """Record a sign-off as `actor`; return the exit code."""
    _as(act, actor)
    return tp("--json", "attest", "T-0001", "--role", role, "--result", result).code


@needs_git
@pytest.mark.usefixtures("repo")
def test_done_lists_every_missing_role(tp: Runner) -> None:
    result = tp("--json", "done", "T-0001")
    assert result.code == 1
    assert result.error["code"] == "E_SIGNOFF_MISSING"
    assert result.error["details"]["roles"] == [
        {"role": "rederive", "state": "missing"},
        {"role": "review", "state": "missing"},
    ]


@needs_git
@pytest.mark.usefixtures("repo")
def test_passing_signoffs_from_other_actors_let_it_close(
    tp: Runner, act: pytest.MonkeyPatch
) -> None:
    assert _attest(tp, act, "verifier-1", "rederive", "pass") == 0
    assert _attest(tp, act, "verifier-2", "review", "pass") == 0
    _as(act, "finisher")
    result = tp("--json", "--full", "done", "T-0001")
    assert result.code == 0
    roles = [(item["role"], item["result"]) for item in result.data["attestations"]]
    assert roles == [("rederive", "pass"), ("review", "pass")]


@needs_git
@pytest.mark.usefixtures("repo")
def test_the_builder_cannot_sign_off(tp: Runner, act: pytest.MonkeyPatch) -> None:
    _as(act, "builder")
    result = tp("--json", "attest", "T-0001", "--role", "review", "--result", "pass")
    assert result.code == 1
    assert result.error["code"] == "E_SIGNOFF_ACTOR"


@needs_git
def test_a_change_to_the_work_makes_a_signoff_stale_but_the_store_does_not(
    tp: Runner, act: pytest.MonkeyPatch, repo: Path
) -> None:
    _attest(tp, act, "verifier-1", "rederive", "pass")
    _attest(tp, act, "verifier-2", "review", "pass")
    commit_all(repo, "chore(plan): record sign-offs")
    assert tp("--json", "status").code == 0
    write(repo, "src/x.py", "X = 2\n")
    commit_all(repo, "fix: after review")
    result = tp("--json", "done", "T-0001")
    assert result.error["code"] == "E_SIGNOFF_MISSING"
    assert result.error["details"]["roles"] == [
        {"role": "rederive", "state": "stale"},
        {"role": "review", "state": "stale"},
    ]


@needs_git
def test_a_commit_of_only_the_store_keeps_a_signoff_current(
    tp: Runner, act: pytest.MonkeyPatch, repo: Path
) -> None:
    _attest(tp, act, "verifier-1", "rederive", "pass")
    _attest(tp, act, "verifier-2", "review", "pass")
    tp("note", "T-0001", "reviewed")
    commit_all(repo, "chore(plan): record sign-offs")
    assert tp("--json", "done", "T-0001").code == 0


@needs_git
@pytest.mark.usefixtures("repo")
def test_a_later_pass_replaces_an_earlier_fail(tp: Runner, act: pytest.MonkeyPatch) -> None:
    _attest(tp, act, "verifier-1", "rederive", "pass")
    _attest(tp, act, "verifier-2", "review", "fail")
    refused = tp("--json", "done", "T-0001")
    assert refused.error["details"]["roles"] == [{"role": "review", "state": "failed"}]
    _attest(tp, act, "verifier-2", "review", "pass")
    assert tp("--json", "done", "T-0001").code == 0


@needs_git
@pytest.mark.usefixtures("repo")
def test_the_blind_view_has_no_signoffs(tp: Runner, act: pytest.MonkeyPatch) -> None:
    _attest(tp, act, "verifier-1", "review", "fail")
    assert tp("--json", "show", "T-0001").data["attestations"][0]["role"] == "review"
    assert "attestations" not in tp("--json", "show", "T-0001", "--blind").data


@needs_git
@pytest.mark.usefixtures("repo")
def test_status_lists_a_task_awaiting_signoff(tp: Runner, act: pytest.MonkeyPatch) -> None:
    assert tp("--json", "status").data["awaiting_signoff"] == ["T-0001"]
    _attest(tp, act, "verifier-1", "rederive", "pass")
    _attest(tp, act, "verifier-2", "review", "pass")
    assert tp("--json", "status").data["awaiting_signoff"] == []


def test_a_task_without_a_ruled_tag_closes_as_before(tp: Runner, store_root: Path) -> None:
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(RULES)
    tp("add", "Plain", "--tag", "docs", "--verify", OK_CMD)
    tp("start", "T-0001")
    result = tp("--json", "--full", "done", "T-0001")
    assert result.code == 0
    assert "attestations" not in result.data


def test_a_signoff_needs_a_doing_task(tp: Runner, store_root: Path) -> None:
    del store_root
    tp("add", "Plain", "--verify", OK_CMD)
    result = tp("--json", "attest", "T-0001", "--role", "review", "--result", "pass")
    assert result.code == 1
    assert result.error["code"] == "E_TRANSITION"


def test_a_failing_verify_keeps_a_task_out_of_awaiting_signoff(
    tp: Runner, store_root: Path
) -> None:
    with (store_root / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(RULES)
    tp("add", "Core", "--tag", "calc", "--verify", BAD_CMD)
    tp("start", "T-0001")
    assert tp("--json", "status").data["awaiting_signoff"] == ["T-0001"]
    tp("verify", "T-0001")
    assert tp("--json", "status").data["awaiting_signoff"] == []


@needs_git
def test_a_tag_implied_by_the_paths_needs_its_signoffs_and_is_recorded(
    tp: Runner, act: pytest.MonkeyPatch, repo: Path
) -> None:
    rule = '\n[[path_rules]]\nglob = "src/core/**"\naction = "tag"\ntag = "core"\n'
    rule += '\n[[signoff_rules]]\ntag = "core"\nroles = ["audit"]\n'
    with (repo / ".plan" / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write(rule)
    _attest(tp, act, "verifier-1", "rederive", "pass")
    _attest(tp, act, "verifier-2", "review", "pass")
    commit_all(repo, "chore: base")
    git(repo, "switch", "-q", "-c", "work")
    write(repo, "src/core/y.py", "Y = 1\n")
    commit_all(repo, "feat: core")
    result = tp("--json", "done", "T-0001")
    assert result.error["details"]["roles"][-1] == {"role": "audit", "state": "missing"}
    assert "core" in tp("--json", "show", "T-0001").data["tags"]
