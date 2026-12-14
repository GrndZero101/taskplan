"""Fixtures every test gets, plus helpers for running `tp` through `main`.

Isolation: no `TP_*` variable from the developer's shell, `TP_REGISTRY` inside `tmp_path`, the
working directory moved into `tmp_path` (so the real repo's `.plan/` is never found), git's
repository search kept inside `tmp_path` (so no test shares an outer clone's id mark), loguru
reset after each test, and no inherited `COLUMNS` (below).

Verify commands run through the current Python (`TP_VERIFY_SHELL`), so tests need no bash and
behave the same on Windows and POSIX: a verify command is Python source, e.g. `raise SystemExit(1)`.
"""

import os

# Rich fixes a console's width for good when `COLUMNS` is set as the console is built, and
# `taskplan.output` builds its consoles on import, just below. A `COLUMNS` inherited from the
# caller, such as a Claude Code hook or a CI runner, would then outrank every test's
# `monkeypatch.setenv("COLUMNS", ...)`. Unset, the consoles read it afresh on every render.
os.environ.pop("COLUMNS", None)

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from loguru import logger

from taskplan.cli import main
from taskplan.config import ENV_PREFIX
from taskplan.registry import REGISTRY_ENV_VAR
from taskplan.skill_scope import CLAUDE_CONFIG_ENV_VAR
from tests.helpers import FixedClock, Result, Runner


@pytest.fixture(autouse=True)
def _isolate_settings_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Clear every variable `Settings` would read, so a developer's shell cannot steer a test.

    `TP_REGISTRY` is then pointed into `tmp_path`, so no test reads or writes the host's registry,
    and `CLAUDE_CONFIG_DIR` likewise, so none touches the host's user-level skill.
    """
    for name in list(os.environ):
        if name.upper().startswith(ENV_PREFIX):
            monkeypatch.delenv(name)
    monkeypatch.setenv(REGISTRY_ENV_VAR, str(tmp_path / "user-config" / "projects.toml"))
    monkeypatch.setenv(CLAUDE_CONFIG_ENV_VAR, str(tmp_path / "claude-home"))


@pytest.fixture(autouse=True)
def _isolate_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Run every test from `tmp_path`, so the store search never finds the real repo's `.plan/`."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _isolate_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep git's search for a repository inside `tmp_path`, so no store finds an outer clone.

    A store in a git repository numbers its ids past a mark in the clone's git directory. Should
    the temp directory lie inside some repository, every test's store would share that mark;
    the ceiling stops the search before it leaves `tmp_path`, and no inherited `GIT_DIR` points
    git elsewhere either.
    """
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    """Drop any sink a test added through `configure_logging`."""
    yield
    logger.remove()


@pytest.fixture
def tp(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Runner:
    """Return a function running `tp ARGS...` through `main`, capturing exit code and output."""
    monkeypatch.setenv("TP_VERIFY_SHELL", sys.executable)
    capsys.readouterr()

    def run(*args: str) -> Result:
        code = main(list(args))
        captured = capsys.readouterr()
        return Result(code=code, out=captured.out, err=captured.err)

    return run


@pytest.fixture
def store_root(tp: Runner, tmp_path: Path) -> Path:
    """Return a repo root with an initialized `.plan/` store."""
    assert tp("init").code == 0
    return tmp_path


@pytest.fixture
def clock() -> FixedClock:
    """Return a deterministic clock."""
    return FixedClock()
