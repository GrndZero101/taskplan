"""The Decisions tab of `tp ui`: its rows across projects, its card, and settling through `n`."""

import json
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable

from taskplan import actions
from taskplan.models import DecisionMode, Option, Question
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.tui.decision_rows import (
    AGENT,
    AS_RECOMMENDED,
    CUSTOM,
    card_markdown,
    number_of,
    picks,
    task_key_of,
)
from taskplan.tui.decisions_screen import DecisionsScreen
from taskplan.tui.keys import help_rows
from taskplan.tui.start import MINE
from taskplan.tui.widgets import Choice, TextPrompt
from taskplan.waits import WaitReader
from tests.helpers import Runner, env_registry, ui_project

SIZE = (120, 32)
ASKED = "2026-12-07T00:00:00Z"


def _app() -> TpApp:
    """Return the app over every registered project, opening on Mine."""
    registry = env_registry()
    return TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry, start=MINE)


def _question(recommended: str | None = "b") -> Question:
    """Return decision 1, three options, `b` recommended unless told otherwise."""
    options = [Option(key="a", label="Mine first"), Option(key="b", label="Yours first", cost="1d")]
    mode = DecisionMode.provisional if recommended else DecisionMode.blocking
    return Question(
        n=1,
        ts=ASKED,
        actor="agent",
        text="Which order?",
        context="Both work.",
        options=options,
        recommended=recommended,
        mode=mode,
    )


def _ask(tp: Runner, project: str, task: str, *extra: str) -> None:
    """Ask a two-option decision on `project:task`, `b` recommended unless `extra` says else."""
    flags = list(extra) or ["--recommend", "b"]
    tp("--project", project, "ask", task, "Which order?", "--option", "Mine first: an hour",
       "--option", "Yours first: a day", "--context", "Both work.", *flags)  # fmt: skip


def _record(root: Path, task_id: str) -> dict[str, object]:
    """Return the stored record of `task_id`."""
    lines = (root / ".plan" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    return next(record for record in records if record.get("id") == task_id)


def _resolution(root: Path, task_id: str) -> dict[str, object]:
    """Return decision 1's resolution on `task_id`, or an empty dict while it has none."""
    questions = _record(root, task_id)["questions"]
    assert isinstance(questions, list)
    first = questions[0]
    assert isinstance(first, dict)
    return first.get("resolution") or {}


def _keys(app: TpApp) -> list[str]:
    """Return the Decisions tab's row keys."""
    table = app.screen.query_one("#decisions", DataTable)
    return [str(row.value) for row in table.rows]


def test_row_keys_name_the_task_and_number() -> None:
    assert task_key_of("api:T-0003#2") == "api:T-0003"
    assert number_of("api:T-0003#2") == 2
    assert number_of("api:T-0003") is None
    assert task_key_of(None) is None


def test_card_shows_question_context_options_and_recommendation() -> None:
    card = card_markdown(_question())
    assert "**Which order?**" in card
    assert "Both work." in card
    assert "- **a)** Mine first" in card
    assert "- **b)** Yours first — 1d ★ recommended" in card
    assert "```" not in card


def test_picks_offer_each_option_then_the_hand_offs() -> None:
    found = picks("api", "T-0001", _question())
    labels = [pick.label for pick in found]
    assert labels == [
        "a) Mine first",
        "b) Yours first — 1d (recommended)",
        AS_RECOMMENDED,
        AGENT,
        CUSTOM,
    ]
    assert found[0].request == actions.Decide("api", "T-0001", 1, choice="a")
    assert found[2].request == actions.Decide("api", "T-0001", 1, recommended=True)
    assert found[3].request == actions.Decide("api", "T-0001", 1, agent=True)
    assert isinstance(found[4].request, actions.Answer)


def test_picks_leave_out_as_recommended_without_a_recommendation() -> None:
    labels = [pick.label for pick in picks("api", "T-0001", _question(recommended=None))]
    assert AS_RECOMMENDED not in labels


def test_help_lists_the_tab_and_its_key() -> None:
    rows = help_rows()
    assert any(label == "5" and text == "Decisions tab" for _, label, text in rows)
    assert any(label == "n" and "decision" in text for _, label, text in rows)


@pytest.mark.asyncio
async def test_tab_lists_decisions_across_projects_blocking_first(
    tp: Runner, tmp_path: Path
) -> None:
    ui_project(tp, tmp_path)
    ui_project(tp, tmp_path, "ops")
    tp("--project", "api", "add", "Build")
    tp("--project", "ops", "add", "Deploy")
    tp("--project", "ops", "add", "Rotate")
    _ask(tp, "api", "T-0001")
    _ask(tp, "ops", "T-0002", "--blocking")
    tp("--project", "ops", "ask", "T-0001", "Plain question?")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("5")
        await pilot.pause()
        assert isinstance(app.screen, DecisionsScreen)
        assert _keys(app) == ["ops:T-0002#1", "api:T-0001#1"]


@pytest.mark.asyncio
async def test_detail_opens_with_the_card(tp: Runner, tmp_path: Path) -> None:
    ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    _ask(tp, "api", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("5")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, DecisionsScreen)
        view = screen.panel_view(screen.cursor_key())
        assert view.runbook is not None
        assert view.runbook.markdown.startswith("### Decision 1 · provisional")
        assert view.title.startswith("api:T-0001")


async def _pick(app: TpApp, pilot: Pilot, downs: int) -> None:
    """Press `n` on the Decisions tab, move down `downs` options and pick it."""
    await pilot.press("5", "n")
    await pilot.pause()
    assert isinstance(app.screen, Choice)
    await pilot.press(*(["down"] * downs), "enter")
    await app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.asyncio
async def test_n_picks_an_option_and_the_tab_reloads(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    _ask(tp, "api", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _pick(app, pilot, 0)
        assert _resolution(root, "T-0001")["choice"] == "a"
        assert _resolution(root, "T-0001")["via"] == "owner"
        assert isinstance(app.screen, DecisionsScreen)
        assert _keys(app) == []


@pytest.mark.asyncio
async def test_n_takes_the_recommendation(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    _ask(tp, "api", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _pick(app, pilot, 2)
        assert _resolution(root, "T-0001")["via"] == "recommended"
        assert _resolution(root, "T-0001")["choice"] == "b"


@pytest.mark.asyncio
async def test_n_hands_the_decision_to_the_agent(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    _ask(tp, "api", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await _pick(app, pilot, 3)
        questions = _record(root, "T-0001")["questions"]
        assert isinstance(questions, list)
        assert questions[0]["delegated"]["by"]
        assert _keys(app) == []


@pytest.mark.asyncio
async def test_n_custom_answer_asks_for_text(tp: Runner, tmp_path: Path) -> None:
    root = ui_project(tp, tmp_path)
    tp("--project", "api", "add", "Build")
    _ask(tp, "api", "T-0001")
    app = _app()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("5", "n")
        await pilot.pause()
        await pilot.press("down", "down", "down", "down", "enter")
        await pilot.pause()
        assert isinstance(app.screen, TextPrompt)
        await pilot.press("b", "o", "t", "h", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert _resolution(root, "T-0001")["via"] == "custom"
