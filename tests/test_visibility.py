"""Visibility: what a public store may name, and the origin a private store leaves in a public one.

The end-to-end tests have the current directory's store, `home`, and a registered project `api`
beside it, each made private or left public by its `.plan/config.toml`.
"""

import json
import tomllib
from pathlib import Path

import pytest
import tomli_w

from taskplan.errors import ErrorCode, TpError
from taskplan.visibility import (
    PRIVATE,
    PUBLIC,
    Visibility,
    check_wait,
    home_visibility,
    may_name,
    visible_origin,
)
from tests.helpers import OK_CMD, Runner


def _set(root: Path, key: str, value: object) -> None:
    """Set `key` in the store's config file at `root`."""
    config = root / ".plan" / "config.toml"
    values = tomllib.loads(config.read_text(encoding="utf-8"))
    values[key] = value
    config.write_text(tomli_w.dumps(values), encoding="utf-8")


def _last_origin(root: Path) -> object:
    """Return the `origin` of the last event in the store at `root`, or None."""
    lines = (root / ".plan" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return json.loads(lines[-1]).get("origin")


@pytest.fixture
def api(tp: Runner, tmp_path: Path) -> Path:
    """Return a registered project `api` beside a registered store `home` in the cwd."""
    assert tp("init", "--register", "home").code == 0
    root = tmp_path / "elsewhere" / "api"
    root.mkdir(parents=True)
    assert tp("init", "--root", str(root), "--register", "api").code == 0
    return root


# The rules


@pytest.mark.parametrize(
    ("store", "target", "allowed"),
    [
        (PRIVATE, PRIVATE, True),
        (PRIVATE, PUBLIC, True),
        (PRIVATE, None, True),
        (PUBLIC, PUBLIC, True),
        (PUBLIC, PRIVATE, False),
        (PUBLIC, None, False),
    ],
)
def test_who_may_name_whom(store: Visibility, target: Visibility | None, *, allowed: bool) -> None:
    assert may_name(store, target) is allowed


def test_a_public_store_may_not_wait_on_a_private_project() -> None:
    with pytest.raises(TpError) as exc:
        check_wait(PUBLIC, "keys", PRIVATE)
    assert exc.value.code is ErrorCode.E_VISIBILITY
    assert exc.value.exit_code == 1
    assert "keys is private" in exc.value.message


def test_an_unreadable_target_counts_as_private() -> None:
    with pytest.raises(TpError) as exc:
        check_wait(PUBLIC, "keys", None)
    assert "cannot be read" in exc.value.message
    check_wait(PRIVATE, "keys", None)


@pytest.mark.parametrize(
    ("caller", "target", "recorded"),
    [
        (PRIVATE, PUBLIC, "external"),
        (PRIVATE, PRIVATE, "home"),
        (PUBLIC, PUBLIC, "home"),
        (PUBLIC, PRIVATE, "home"),
    ],
)
def test_visible_origin(caller: Visibility, target: Visibility, recorded: str) -> None:
    assert visible_origin("home", caller, target) == recorded


# Reading a store's visibility


def test_home_visibility_defaults_to_public(tmp_path: Path) -> None:
    assert home_visibility(tmp_path) == PUBLIC
    (tmp_path / ".plan").mkdir()
    (tmp_path / ".plan" / "config.toml").write_text('prefix = "T"\n', encoding="utf-8")
    assert home_visibility(tmp_path) == PUBLIC


def test_home_visibility_reads_private(tmp_path: Path) -> None:
    (tmp_path / ".plan").mkdir()
    (tmp_path / ".plan" / "config.toml").write_text('visibility = "private"\n', encoding="utf-8")
    assert home_visibility(tmp_path) == PRIVATE


@pytest.mark.parametrize("text", ['visibility = "secret"\n', "visibility = = 1\n"])
def test_home_visibility_refuses_a_bad_file(tmp_path: Path, text: str) -> None:
    (tmp_path / ".plan").mkdir()
    (tmp_path / ".plan" / "config.toml").write_text(text, encoding="utf-8")
    with pytest.raises(TpError) as exc:
        home_visibility(tmp_path)
    assert exc.value.code is ErrorCode.E_VALIDATION


# The setting


def test_the_setting_accepts_only_public_or_private(tp: Runner, store_root: Path) -> None:
    _set(store_root, "visibility", "secret")
    result = tp("status", "--json")
    assert result.code == 1
    assert result.error["code"] == "E_VALIDATION"
    assert "visibility" in result.error["message"]


def test_features_reports_visibility_in_use(tp: Runner, store_root: Path) -> None:
    rows = {row["name"]: row for row in tp("features", "--json").data["features"]}
    assert rows["visibility"]["used"] is False
    assert rows["visibility"]["introduced"] == "0.4.0"
    _set(store_root, "visibility", "private")
    rows = {row["name"]: row for row in tp("features", "--json").data["features"]}
    assert rows["visibility"]["used"] is True


# The origin a foreign write records


@pytest.mark.parametrize(
    ("home_private", "api_private", "recorded"),
    [
        (True, False, "external"),
        (True, True, "home"),
        (False, False, "home"),
        (False, True, "home"),
    ],
)
def test_a_private_caller_is_external_in_a_public_store(
    tp: Runner, api: Path, *, home_private: bool, api_private: bool, recorded: str
) -> None:
    if home_private:
        _set(Path.cwd(), "visibility", "private")
    if api_private:
        _set(api, "visibility", "private")
    assert tp("--project", "api", "add", "Remote task", "--verify", OK_CMD).code == 0
    assert _last_origin(api) == recorded
