"""Shared test helpers: a `tp` run's result, verify commands, a clock, TUI projects, an estate.

The estate (`unlock_estate`) is the two projects, one git-backed, that `tp plan unlock` and the Unlock
screen walk.
"""

import dataclasses
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from taskplan.registry import REGISTRY_ENV_VAR, Registry, load_registry
from tests.gitrepo import commit_all, give_git_identity, hide_git_config, init_repo

# Verify commands are Python source; the `tp` fixture sets TP_VERIFY_SHELL to this interpreter.
OK_CMD = "raise SystemExit(0)"
BAD_CMD = "print('boom'); raise SystemExit(3)"
SLOW_CMD = "import time; time.sleep(30)"


@dataclasses.dataclass(frozen=True)
class Result:
    """What one `tp` invocation produced."""

    code: int
    out: str
    err: str

    def json(self) -> dict[str, Any]:
        """Return stdout parsed as the single JSON object it must be."""
        return json.loads(self.out)

    @property
    def data(self) -> Any:
        """Return the `data` of a successful JSON envelope."""
        payload = self.json()
        assert payload["ok"] is True, payload
        return payload["data"]

    @property
    def error(self) -> dict[str, Any]:
        """Return the `error` of a failed JSON envelope."""
        payload = self.json()
        assert payload["ok"] is False, payload
        return payload["error"]


class FixedClock:
    """A clock that starts at a fixed instant and ticks one minute per reading."""

    def __init__(self, start: datetime = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)) -> None:
        """Start at `start`."""
        self.current = start

    def __call__(self) -> datetime:
        """Return the current instant, then advance a minute."""
        value = self.current
        self.current += timedelta(minutes=1)
        return value


Runner = Callable[..., Result]


def ui_project(tp: Runner, tmp_path: Path, name: str = "api", group: str | None = None) -> Path:
    """Register an initialised project, in `group` when given, and return its root.

    The TUI acts on a project as `tp --project` does, which reads none of the tests' `TP_*`
    variables, so the project's own config turns the terminal check off and runs verify commands
    with this Python.
    """
    root = tmp_path / "work" / name
    root.mkdir(parents=True)
    grouped = ["--group", group] if group else []
    assert tp("init", "--root", str(root), "--register", name, *grouped, "--json").code == 0
    config = root / ".plan" / "config.toml"
    text = config.read_text(encoding="utf-8").replace(
        'verify_shell = "bash"', f"verify_shell = {json.dumps(sys.executable)}"
    )
    config.write_text(text + "approve_requires_tty = false\n", encoding="utf-8")
    return root


def env_registry() -> Registry:
    """Return the registry the `tp` fixture points `TP_REGISTRY` at."""
    return load_registry(Path(os.environ[REGISTRY_ENV_VAR]))


def unlock_estate(tp: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Register `home` and `api`, with M-0001 in api's working tree only; return api's root.

    `home` (the cwd's store) holds T-0001 waiting on `api:M-0001`. `api` is a git repository on
    `main` whose committed plan is empty; M-0001 and its human child A-0001 exist only in its
    working tree, so the wait is on a task `main` does not hold yet.
    """
    hide_git_config(monkeypatch, tmp_path)
    give_git_identity(monkeypatch)
    assert tp("init", "--register", "home").code == 0
    api = tmp_path / "elsewhere" / "api"
    api.mkdir(parents=True)
    init_repo(api)
    assert tp("init", "--root", str(api), "--prefix", "A", "--register", "api").code == 0
    commit_all(api, "chore: plan")
    assert tp("--project", "api", "add", "Open the API", "--kind", "milestone").code == 0
    args = ["--project", "api", "add", "Pick a vendor", "--parent", "M-0001", "--owner", "human"]
    assert tp(*args).code == 0
    assert tp("add", "Use the API", "--verify", OK_CMD, "--wait", "api:M-0001").code == 0
    return api
