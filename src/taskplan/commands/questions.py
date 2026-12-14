"""`tp question ask`, `tp question answer` and `tp question list`: questions recorded instead of asked, and their answers.

`tp question ask` never changes a task's status, so a question can wait for the next stop. `tp question answer` has
no terminal rule: in an attended session the agent records what the owner said. `tp question list`
lists them across the store, `--open` only those still unanswered.
"""

import dataclasses
from datetime import datetime
from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from .. import actions
from ..decide_many import parse_decide_args
from ..deciding import DecisionRequest, record_decision
from ..decisions import DecisionState, is_decision, state_of
from ..models import Task, id_sort_key
from ..options import Runtime, qualify_ids, runtime
from ..settling import Settle, Settled
from .args import TaskIdArg, task_result

QuestionArg = Annotated[str, typer.Argument(help="The question.", show_default=False)]
NumberArg = Annotated[
    int, typer.Argument(help="The question's number on the task.", min=1, show_default=False)
]
AnswerArg = Annotated[str, typer.Argument(help="The answer.", show_default=False)]
OpenOption = Annotated[bool, typer.Option("--open", help="Only questions with no answer yet.")]
TargetsArg = Annotated[
    list[str],
    typer.Argument(
        help="ID N [KEY] for one decision; or targets ID:N and ID:all, then an optional KEY.",
        show_default=False,
    ),
]
RecommendedOption = Annotated[
    bool, typer.Option("--recommended", help="Settle on the recommended option.")
]
AgentOption = Annotated[
    bool, typer.Option("--agent", help="Hand the decision to the agent to settle, with a note.")
]
NoteOption = Annotated[str | None, typer.Option("--note", help="Why; required from the agent.")]
OptionOption = Annotated[
    list[str] | None,
    typer.Option(
        "--option",
        help="A choice, 'label: cost'; 2 or 3 make the question a decision, keyed a, b, c.",
    ),
]
RecommendOption = Annotated[
    str | None,
    typer.Option("--recommend", help="The option key you recommend; required unless --blocking."),
]
ContextOption = Annotated[
    str | None, typer.Option("--context", help="The few lines the owner needs to choose.")
]
BlockingOption = Annotated[
    bool,
    typer.Option("--blocking", help="Block the item until the decision is settled."),
]


@dataclasses.dataclass(frozen=True)
class QuestionRow:
    """One question as `tp question list` lists it."""

    task: str
    n: int
    actor: str
    text: str
    ts: datetime
    answer: str | None
    answered_at: datetime | None
    answered_by: str | None
    # A decision's state (waiting, delegated, settled); None for a free-text question.
    decision: str | None = None


def ask_command(  # noqa: PLR0913 - typer takes each option as a parameter
    ctx: typer.Context,
    task_id: TaskIdArg,
    text: QuestionArg,
    *,
    options: OptionOption = None,
    recommend: RecommendOption = None,
    context: ContextOption = None,
    blocking: BlockingOption = False,
) -> None:
    """Record a question for the owner; with options, a decision.

    A decision goes ahead on its recommendation and leaves the status alone, unless --blocking
    blocks the item until it is settled.
    """
    rt = runtime(ctx)
    request = DecisionRequest(text, tuple(options or ()), recommend, context, blocking=blocking)
    with rt.store().transaction(rt.settings.actor) as tx:
        question = record_decision(tx, task_id, request)
        task = tx.get(task_id)
    whole = {"task": task_id, **question.model_dump(mode="json")}
    data = task_result(task, whole, full=rt.settings.full, n=question.n)
    rt.emitter.ok(
        data, Text(f"{task_id} question {question.n}: {question.text}"), brief=str(question.n)
    )


def answer_command(
    ctx: typer.Context, task_id: TaskIdArg, number: NumberArg, text: AnswerArg
) -> None:
    """Record the owner's answer to a task's question N."""
    rt = runtime(ctx)
    settled = actions.answer(rt, actions.Answer(rt.settings.project, task_id, number, text))
    _emit_settled(rt, task_id, settled, f"{task_id} question {number} answered")


def decide_command(
    ctx: typer.Context,
    targets: TargetsArg,
    *,
    recommended: RecommendedOption = False,
    agent: AgentOption = False,
    note: NoteOption = None,
) -> None:
    """Settle decisions: pick an option, take the recommendation, or hand them to the agent.

    One decision: tp question decide ID N [KEY]. Several, all or none:
    tp question decide M-0014:1 T-0082:all --recommended, where ID:all is every decision on ID
    still waiting on you, and a key a, b or c after the targets applies to each.
    """
    parsed = parse_decide_args(targets)
    ids = qualify_ids(ctx, [target.task_id for target in parsed.targets], "decide")
    aimed = tuple(
        dataclasses.replace(target, task_id=bare)
        for target, bare in zip(parsed.targets, ids, strict=True)
    )
    rt = runtime(ctx)
    how = Settle("", 0, choice=parsed.choice, recommended=recommended, agent=agent, note=note)
    first = aimed[0]
    if parsed.single and first.number is not None:
        _decide_one(rt, first.task_id, first.number, how)
        return
    _emit_many(rt, actions.decide_many(rt, aimed, how))


def _decide_one(rt: Runtime, task_id: str, number: int, how: Settle) -> None:
    """Settle decision `number` of `task_id` and print it, as the one-target form always has."""
    request = actions.Decide(
        rt.settings.project,
        task_id,
        number,
        choice=how.choice,
        recommended=how.recommended,
        agent=how.agent,
        note=how.note,
    )
    settled = actions.decide(rt, request)
    _emit_settled(rt, task_id, settled, _settle_text(task_id, settled))


def _settle_text(task_id: str, settled: Settled) -> str:
    """Return the line saying how a decision of `task_id` was settled, or that it was handed on."""
    question = settled.question
    if question.delegated is not None and question.answer is None:
        return f"{task_id} decision {question.n} handed to the agent"
    return f"{task_id} decision {question.n} settled: {question.answer}"


def _emit_many(rt: Runtime, outcomes: list[Settled]) -> None:
    """Print each decision a several-target call settled: a line each, and `settled` in JSON."""
    entries: list[dict[str, object]] = []
    lines: list[str] = []
    briefs: list[str] = []
    for settled in outcomes:
        task_id = settled.task.id
        data, text = _settled_parts(rt, task_id, settled, _settle_text(task_id, settled))
        entries.append({**data, "n": settled.question.n})
        lines.append(text)
        briefs.append(f"{task_id}:{settled.question.n}")
    rt.emitter.ok({"settled": entries}, Text("\n".join(lines)), brief="\n".join(briefs))


def _emit_settled(rt: Runtime, task_id: str, settled: Settled, text: str) -> None:
    """Print a settled question's task, and say when it was unblocked or a rework task added."""
    data, line = _settled_parts(rt, task_id, settled, text)
    rt.emitter.ok(data, Text(line), brief=str(settled.question.n))


def _settled_parts(
    rt: Runtime, task_id: str, settled: Settled, text: str
) -> tuple[dict[str, object], str]:
    """Return a settled question's JSON and its line, saying when it unblocked or added rework.

    The JSON is the task's ack, `unblocked`, and `rework` when one was added; with --full, the
    question itself, as 0.9.0 did.
    """
    outcome = {
        "unblocked": settled.unblocked,
        "rework": settled.rework.id if settled.rework else None,
    }
    whole = {"task": task_id, **settled.question.model_dump(mode="json"), **outcome}
    data = task_result(settled.task, whole, full=rt.settings.full, **outcome)
    if settled.unblocked:
        text = f"{text}; {task_id} is unblocked"
    if settled.rework is not None:
        text = f"{text}; rework added as {settled.rework.id}"
    return data, text


def _answer_cell(row: QuestionRow) -> str:
    """Return the Answer column: the answer, `(with the agent)`, `(decision)` or `(open)`."""
    if row.answer is not None:
        return row.answer
    if row.decision == str(DecisionState.delegated):
        return "(with the agent)"
    if row.decision is not None:
        return "(decision: tp question decisions)"
    return "(open)"


def _table(rows: list[QuestionRow]) -> Table:
    """Return the questions as a table for a person."""
    table = Table(show_edge=False, pad_edge=False)
    for column in ("Task", "#", "Asked by", "Question", "Answer"):
        table.add_column(column, overflow="fold")
    for row in rows:
        table.add_row(row.task, str(row.n), row.actor, row.text, _answer_cell(row))
    return table


def questions_command(ctx: typer.Context, *, only_open: OpenOption = False) -> None:
    """List the questions across the store, with task, number, who asked and any answer."""
    rt = runtime(ctx)
    tasks = sorted(rt.store().load_tasks(), key=_by_id)
    rows: list[QuestionRow] = []
    for task in tasks:
        for question in task.questions:
            if only_open and question.answer is not None:
                continue
            rows.append(
                QuestionRow(
                    task=task.id,
                    n=question.n,
                    actor=question.actor,
                    text=question.text,
                    ts=question.ts,
                    answer=question.answer,
                    answered_at=question.answered_at,
                    answered_by=question.answered_by,
                    decision=str(state_of(question)) if is_decision(question) else None,
                )
            )
    brief = "\n".join(f"{row.task}#{row.n}" for row in rows)
    rt.emitter.ok(rows, _table(rows), brief=brief)


def _by_id(task: Task) -> tuple[str, int]:
    """Return the sort key that orders tasks by id."""
    return id_sort_key(task.id)
