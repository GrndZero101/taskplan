"""Store features and the version floor: what keeps an older `tp` from ignoring a newer rule.

A feature held in data registers its name in the `features` line of `.plan/config.toml` while the
data uses it; a `tp` that does not know a listed name, or is older than `min_tp_version`, may read
the store but not write to it. The tests drive the data feature through the store directly, so
they hold whichever command sets it.
"""

from pathlib import Path

import pytest

from taskplan.compat import is_older, parse_version, store_refusal
from taskplan.errors import ErrorCode
from taskplan.feature_line import planned_config_text, set_features_line
from taskplan.store import Store
from tests.helpers import OK_CMD, Runner

CONFIG_WITH_COMMENTS = (
    '# project settings, kept by hand\nprefix = "T"\nverify_timeout = 600  # seconds\n\n# the end\n'
)


def _config(root: Path) -> Path:
    """Return the store's config file."""
    return root / ".plan" / "config.toml"


def _with_features(root: Path, names: list[str]) -> None:
    """Set the store's features line to `names`, replacing the one its writes made."""
    config = _config(root)
    text = config.read_text(encoding="utf-8")
    config.write_text(set_features_line(text, names), encoding="utf-8", newline="\n")


def _set_needs_decision(root: Path, task_id: str, *, value: bool) -> None:
    """Mark or unmark a task as blocked on a decision, through a store transaction."""
    store = Store.at(root)
    with store.transaction("tester") as tx:
        task = tx.get(task_id)
        data = task.model_dump()
        if value:
            data["needs_decision"] = True
        else:
            data.pop("needs_decision", None)
        tx.replace(type(task).model_validate(data), "edit")


def test_a_store_using_no_other_new_feature_registers_only_status_since(
    tp: Runner, store_root: Path
) -> None:
    before = _config(store_root).read_text(encoding="utf-8")
    tp("add", "One", "--verify", OK_CMD)
    tp("start", "T-0001")
    tp("note", "T-0001", "progress")
    assert tp("done", "T-0001").code == 0
    assert tp("check").code == 0
    # Every task written since 0.11.0 records when it entered its status (status-since).
    expected = before + 'features = ["status-since"]\n'
    assert _config(store_root).read_text(encoding="utf-8") == expected


def test_data_using_a_feature_registers_it_and_keeps_every_other_line(
    tp: Runner, store_root: Path
) -> None:
    config = _config(store_root)
    config.write_text(CONFIG_WITH_COMMENTS, encoding="utf-8", newline="\n")
    tp("add", "One", "--verify", OK_CMD)
    _set_needs_decision(store_root, "T-0001", value=True)
    expected = CONFIG_WITH_COMMENTS + 'features = ["needs-decision", "status-since"]\n'
    assert config.read_bytes() == expected.encode()
    _set_needs_decision(store_root, "T-0001", value=False)
    alone = CONFIG_WITH_COMMENTS + 'features = ["status-since"]\n'
    assert config.read_bytes() == alone.encode()


def test_an_unknown_feature_allows_reads_and_refuses_writes(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    _with_features(store_root, ["from-the-future", "status-since"])
    status = tp("--json", "status")
    assert status.code == 0
    assert "from-the-future" in status.err
    assert tp("--json", "show", "T-0001").code == 0
    refused = tp("--json", "add", "x", "--verify", "true")
    assert refused.code == 1
    assert refused.error["code"] == "E_STORE_FEATURE"
    assert refused.error["details"]["features"] == ["from-the-future"]
    assert "uv tool upgrade taskplan" in refused.error["details"]["hint"]


def test_a_version_floor_above_this_tp_refuses_writes(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    tp("start", "T-0001")
    with _config(store_root).open("a", encoding="utf-8") as handle:
        handle.write('min_tp_version = "99.0"\n')
    refused = tp("--json", "done", "T-0001")
    assert refused.code == 1
    assert refused.error["code"] == "E_TP_TOO_OLD"
    assert refused.error["details"]["min_tp_version"] == "99.0"
    assert tp("--json", "show", "T-0001").data["status"] == "doing"
    assert tp("--json", "verify", "T-0001").error["code"] == "E_TP_TOO_OLD"


def test_a_version_floor_this_tp_meets_changes_nothing(tp: Runner, store_root: Path) -> None:
    with _config(store_root).open("a", encoding="utf-8") as handle:
        handle.write('min_tp_version = "0.1"\n')
    assert tp("--json", "add", "x", "--verify", OK_CMD).code == 0


def test_an_unknown_setting_says_it_may_come_from_a_newer_tp(tp: Runner, store_root: Path) -> None:
    with _config(store_root).open("a", encoding="utf-8") as handle:
        handle.write("future_setting = 1\n")
    result = tp("--json", "status")
    assert result.code == 1
    message = result.error["message"]
    assert "future_setting is not a project setting" in message
    assert "newer tp" in message
    assert "uv tool upgrade taskplan" in message


def test_features_lists_needs_decision_as_a_data_feature(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    rows = {row["name"]: row for row in tp("--json", "features").data["features"]}
    row = rows["needs-decision"]
    assert row["introduced"] == "0.3.0"
    assert row["switch"] == "data"
    assert row["registered"] is True
    assert row["used"] is False
    _set_needs_decision(store_root, "T-0001", value=True)
    data = tp("--json", "features").data
    assert data["store"]["features"] == ["needs-decision", "status-since"]
    assert {row["name"]: row["used"] for row in data["features"]}["needs-decision"] is True


def test_features_reports_a_setting_in_use(tp: Runner, store_root: Path) -> None:
    with _config(store_root).open("a", encoding="utf-8") as handle:
        handle.write('min_tp_version = "0.3"\n')
    rows = {row["name"]: row for row in tp("--json", "features").data["features"]}
    assert rows["min-tp-version"]["used"] is True


def test_features_lists_what_0_10_0_added(tp: Runner) -> None:
    rows = {row["name"]: row for row in tp("--json", "features").data["features"]}
    added = {name for name, row in rows.items() if row["introduced"] == "0.10.0"}
    assert added == {"full-output", "clone-ids", "merge-driver"}
    assert not any(rows[name]["registered"] for name in added)
    assert rows["full-output"]["switch"] == "setting"
    assert rows["full-output"]["settings"] == ["full"]
    assert rows["full-output"]["used"] is False
    full = {row["name"]: row for row in tp("--json", "--full", "features").data["features"]}
    assert full["full-output"]["used"] is True


def test_no_0_10_0_feature_is_written_to_the_store(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    tp("start", "T-0001")
    assert tp("--full", "done", "T-0001").code == 0
    assert 'features = ["status-since"]\n' in _config(store_root).read_text(encoding="utf-8")


def test_check_reports_a_features_line_the_data_does_not_need(tp: Runner, store_root: Path) -> None:
    tp("add", "One", "--verify", OK_CMD)
    _with_features(store_root, ["needs-decision", "status-since"])
    result = tp("--json", "check")
    assert result.code == 1
    codes = [problem["code"] for problem in result.error["details"]["problems"]]
    assert codes == ["features-drift"]


def test_the_features_line_goes_before_the_first_table() -> None:
    text = 'prefix = "T"\n\n[[path_rules]]\nglob = "x/**"\n'
    updated = set_features_line(text, ["needs-decision"])
    assert (
        updated == 'prefix = "T"\n\nfeatures = ["needs-decision"]\n[[path_rules]]\nglob = "x/**"\n'
    )
    assert set_features_line(updated, []) == text


def test_a_features_line_spanning_lines_is_replaced_whole(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('features = [\n  "needs-decision",\n]\nprefix = "T"\n', encoding="utf-8")
    assert planned_config_text(config, []) == 'prefix = "T"\n'


def test_versions_compare_numerically() -> None:
    assert parse_version("0.3.0") == (0, 3)
    assert parse_version("0.10") > parse_version("0.9.9")
    assert is_older("0.2.0", "0.3")
    assert not is_older("0.3.0.dev1", "0.3")
    with pytest.raises(ValueError, match="not a version"):
        parse_version("x")


def test_refusal_prefers_the_unknown_feature() -> None:
    refusal = store_refusal(["x"], "99", installed="0.3.0")
    assert refusal is not None
    assert refusal.code is ErrorCode.E_STORE_FEATURE
    assert store_refusal([], "", installed="0.3.0") is None
    too_old = store_refusal(["needs-decision"], "0.4", installed="0.3.0")
    assert too_old is not None
    assert too_old.code is ErrorCode.E_TP_TOO_OLD
