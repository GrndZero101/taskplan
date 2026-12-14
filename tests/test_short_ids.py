"""Short ids: `M-1` for `M-0001` wherever a command takes an id."""

import typing
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import typer
from typer.models import ArgumentInfo, OptionInfo

from taskplan.cli import app
from taskplan.models import canonical_id
from taskplan.options import expand_id, expand_ids, qualify_subject, qualify_subjects
from taskplan.projects import canonical_ref
from tests.helpers import OK_CMD, Runner

# Every command parameter that names records, by its Python name.
ID_PARAMS = frozenset({
    "task_id",
    "doc_id",
    "run_id",
    "task_ids",
    "ids",
    "milestone_id",
    "parent",
    "dep",
    "wait",
    "doc",
    "replaced_by",
    "add_dep",
    "rm_dep",
    "add_wait",
    "rm_wait",
    "task",
    "run",
})
EXPANDERS = frozenset({qualify_subject, qualify_subjects, expand_id, expand_ids})


@pytest.mark.parametrize(
    ("raw", "full"),
    [
        ("M-1", "M-0001"),
        ("m-1", "M-0001"),
        ("t-0012", "T-0012"),
        ("T-00012", "T-0012"),
        ("T-12345", "T-12345"),
        ("C-3", "C-0003"),
        ("not an id", "not an id"),
        ("T-", "T-"),
    ],
)
def test_canonical_id_expands_a_short_id_and_leaves_anything_else(raw: str, full: str) -> None:
    assert canonical_id(raw) == full


def test_canonical_ref_expands_the_id_after_a_project() -> None:
    assert canonical_ref("api:t-3") == "api:T-0003"
    assert canonical_ref("d-2") == "D-0002"


def _commands(group: typer.Typer, path: str) -> Iterator[tuple[str, Callable[..., object]]]:
    """Yield each command's path and function, through every group."""
    for command in group.registered_commands:
        function = command.callback
        assert function is not None
        yield f"{path} {command.name}", function
    for sub in group.registered_groups:
        assert sub.typer_instance is not None
        yield from _commands(sub.typer_instance, f"{path} {sub.name}")


def _parameters(function: Callable[..., object]) -> Iterator[tuple[str, OptionInfo | ArgumentInfo]]:
    """Yield each typer parameter of `function`, by name."""
    hints = typing.get_type_hints(function, include_extras=True)
    for name, hint in hints.items():
        if typing.get_origin(hint) is not typing.Annotated:
            continue
        for meta in hint.__metadata__:
            if isinstance(meta, (OptionInfo, ArgumentInfo)):
                yield name, meta


def test_every_parameter_that_names_records_expands_short_ids() -> None:
    missing: list[str] = []
    unlisted: list[str] = []
    for path, function in _commands(app, "tp"):
        for name, info in _parameters(function):
            if name.endswith(("_id", "_ids")) and name not in ID_PARAMS:
                unlisted.append(f"{path} {name}")
            if name in ID_PARAMS and info.callback not in EXPANDERS:
                missing.append(f"{path} {name}")
    assert not unlisted, f"name these in ID_PARAMS if they take ids: {unlisted}"
    assert not missing, f"give these an expanding callback: {missing}"


def test_commands_act_on_the_record_a_short_id_names(tp: Runner, store_root: Path) -> None:
    del store_root
    assert tp("add", "Phase", "--kind", "milestone").code == 0
    assert tp("add", "First", "--parent", "m-1", "--verify", OK_CMD).code == 0
    assert tp("add", "Second", "--verify", OK_CMD).code == 0
    assert tp("edit", "T-2", "--add-dep", "t-1").code == 0
    second = tp("--json", "show", "t-2").data
    assert second["id"] == "T-0002"
    assert second["depends_on"] == ["T-0001"]
    assert tp("--json", "show", "T-1").data["parent"] == "M-0001"
    assert tp("start", "T-1").code == 0
    assert tp("done", "t-1").code == 0
    assert tp("--json", "show", "T-0001").data["status"] == "done"


def test_a_short_id_that_names_nothing_names_the_full_id(tp: Runner, store_root: Path) -> None:
    del store_root
    result = tp("--json", "show", "M-7")
    assert result.code == 4
    assert "M-0007" in result.error["message"]
