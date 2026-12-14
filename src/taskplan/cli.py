"""Single entry point: the app, its global options, and every subcommand.

    tp init
    tp task add "Write the parser" --verify "uv run pytest tests/test_parser.py -q"
    tp task next --json
    TP_JSON=1 tp status

Commands are plain functions in `commands/`, registered here by reference. A command that moved
into a group is registered under the group, then under its old top-level name with `alias`: hidden,
and logging the new form (`aliases.py`). Global options
(`--json`, `--full`, `--root`, `--project`, `--quiet`, `--verbose`) may appear anywhere: `main` moves them in front of
the command (`argv.hoist_global_flags`) before typer parses.

Errors: a command raises `TpError`; `main` reports it as `{"ok": false, "error": ...}` in JSON
mode or as a message on stderr, and returns the exit code it maps to (`errors.EXIT_CODES`). A
usage error from typer itself is exit 1 too, with a JSON error object when JSON was asked for.

Why `add_completion=False`: .claude/skills/python-cli-typer/reference/completion.md.
"""

import functools
import os
import sys

import typer
from loguru import logger
from typer.completion import completion_init

from .aliases import alias, alias_group
from .argv import hoist_global_flags, json_requested
from .commands.add import add_command
from .commands.attest import attest_command
from .commands.brief import brief_command
from .commands.changes import changes_command
from .commands.decisions import decisions_command
from .commands.docs import doc_app
from .commands.edit import edit_command
from .commands.export import export_app
from .commands.features import features_command
from .commands.focus import focus_command, unfocus_command
from .commands.hook import hook_app
from .commands.import_ import import_app
from .commands.init import init_command
from .commands.maintenance import scrub_output_command
from .commands.merge_file import merge_file_command
from .commands.mine import mine_command
from .commands.old_names import old_names_command
from .commands.open import open_command
from .commands.park import park_command, unpark_command
from .commands.preflight import preflight_command
from .commands.projects import projects_app
from .commands.query import (
    check_command,
    list_command,
    log_command,
    next_command,
    show_command,
    status_command,
    trailer_command,
)
from .commands.questions import (
    answer_command,
    ask_command,
    decide_command,
    questions_command,
)
from .commands.reconcile import reconcile_command
from .commands.renumber import renumber_command
from .commands.runs import runs_app
from .commands.start import start_command
from .commands.state import (
    approve_command,
    block_command,
    cancel_command,
    done_command,
    note_command,
    reopen_command,
    unblock_command,
    verify_command,
)
from .commands.stats import stats_command
from .commands.tree import tree_command
from .commands.ui import ui_command
from .commands.unlock import unlock_command
from .compat import store_refusal
from .config import JSON_ENV_VAR, PROG_NAME, GlobalOptions, SettingsError, load_settings
from .errors import EXIT_INVALID, ErrorCode, TpError
from .help_sections import RootGroup, TaskGroup
from .logging_setup import configure_logging
from .options import (
    FullOption,
    IconsOption,
    JsonOption,
    LinesOption,
    ProjectOption,
    QuietOption,
    RootOption,
    VerboseOption,
    VersionOption,
)
from .output import report_error
from .typer_entrypoint import run_app

app = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode=None, cls=RootGroup)
app.command("init")(init_command)
app.command("status")(status_command)
app.command("tree")(tree_command)
app.command("mine")(mine_command)
app.command("ui")(ui_command)

# The loop first, then managing tasks, then the owner's verbs (D-0001's three help sections).
TASK_COMMANDS = (
    ("next", next_command),
    ("start", start_command),
    ("brief", brief_command),
    ("verify", verify_command),
    ("note", note_command),
    ("trailer", trailer_command),
    ("done", done_command),
    ("block", block_command),
    ("add", add_command),
    ("edit", edit_command),
    ("show", show_command),
    ("list", list_command),
    ("changes", changes_command),
    ("open", open_command),
    ("unblock", unblock_command),
    ("cancel", cancel_command),
    ("reopen", reopen_command),
    ("attest", attest_command),
    ("approve", approve_command),
)
task_app = typer.Typer(
    no_args_is_help=True,
    help="Work on one task: the loop, and managing tasks.",
    rich_markup_mode=None,
    cls=TaskGroup,
)
for _name, _command in TASK_COMMANDS:
    task_app.command(_name)(_command)
app.add_typer(task_app, name="task")
for _name, _command in TASK_COMMANDS:
    alias(app, _name)(_command)
app.add_typer(doc_app, name="doc")
app.add_typer(hook_app, name="hook")
app.add_typer(runs_app, name="run")
app.add_typer(projects_app, name="projects")

question_app = typer.Typer(no_args_is_help=True, help="Questions and decisions for the owner.")
question_app.command("ask")(ask_command)
question_app.command("answer")(answer_command)
question_app.command("decide")(decide_command)
question_app.command("list")(questions_command)
question_app.command("decisions")(decisions_command)
app.add_typer(question_app, name="question")
alias(app, "ask")(ask_command)
alias(app, "answer")(answer_command)
alias(app, "decide")(decide_command)
alias(app, "questions")(questions_command)
alias(app, "decisions")(decisions_command)

plan_app = typer.Typer(no_args_is_help=True, help="Shape the plan: focus, park, reconcile.")
plan_app.command("focus")(focus_command)
plan_app.command("unfocus")(unfocus_command)
plan_app.command("park")(park_command)
plan_app.command("unpark")(unpark_command)
plan_app.command("reconcile")(reconcile_command)
plan_app.command("unlock")(unlock_command)
app.add_typer(plan_app, name="plan")
alias(app, "focus")(focus_command)
alias(app, "unfocus")(unfocus_command)
alias(app, "park")(park_command)
alias(app, "unpark")(unpark_command)
alias(app, "reconcile")(reconcile_command)
alias(app, "unlock")(unlock_command)

store_app = typer.Typer(no_args_is_help=True, help="Store upkeep: check, log, stats, export.")
store_app.command("check")(check_command)
store_app.command("log")(log_command)
store_app.command("stats")(stats_command)
store_app.command("features")(features_command)
store_app.command("preflight")(preflight_command)
store_app.command("renumber")(renumber_command)
store_app.command("scrub-output")(scrub_output_command)
store_app.command("merge-file")(merge_file_command)
store_app.command("old-names")(old_names_command)
store_app.add_typer(export_app, name="export")
store_app.add_typer(import_app, name="import")
app.add_typer(store_app, name="store")
alias(app, "check")(check_command)
alias(app, "log")(log_command)
alias(app, "stats")(stats_command)
alias(app, "features")(features_command)
alias(app, "preflight")(preflight_command)
alias(app, "renumber")(renumber_command)
alias(app, "scrub-output")(scrub_output_command)
alias_group(app, export_app, "export")
alias_group(app, import_app, "import")
# Kept for good, hidden and silent: tp init writes `tp merge-file` into every clone's git config as
# the .plan/ merge driver, and git runs it on every merge.
app.command("merge-file", hidden=True)(merge_file_command)


@app.callback()
def configure(  # ruff: ignore[too-many-parameters]
    ctx: typer.Context,
    *,
    verbose: VerboseOption = None,
    json_mode: JsonOption = None,
    quiet: QuietOption = None,
    root: RootOption = None,
    project: ProjectOption = None,
    icons: IconsOption = None,
    tree_lines: LinesOption = None,
    full: FullOption = None,
    # Acted on by its eager callback before this body runs, so it is never read here.
    version: VersionOption = False,  # ruff: ignore[unused-function-parameter]
) -> None:
    """Agent-first task and plan tracker. Global options may go anywhere on the line."""
    options = GlobalOptions(
        verbose=verbose,
        json_mode=json_mode,
        quiet=quiet,
        root=root,
        project=project,
        icons=icons,
        tree_lines=tree_lines,
        full=full,
    )
    settings = load_settings(options)
    configure_logging(verbose=settings.verbose)
    refusal = store_refusal(settings.features, settings.min_tp_version)
    if refusal is not None:
        logger.warning("{} ({})", refusal.message, refusal.hint)
    ctx.obj = options


def report_usage_error(message: str, *, json_mode: bool) -> int:
    """Turn a typer usage error into exit 1, adding a JSON error object in JSON mode.

    typer has already printed the message to stderr by the time this runs.

    Args:
        message: The usage error's message.
        json_mode: Whether the run asked for JSON output.

    Returns:
        `EXIT_INVALID`.
    """
    if json_mode:
        report_error(TpError(ErrorCode.E_USAGE, message), json_mode=True)
    return EXIT_INVALID


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns an exit code; never calls sys.exit itself.

    A command fails by raising `TpError` (`errors.py`); this is the one place that reports it.

    Args:
        argv: The arguments after the program name, or `None` to read `sys.argv`.

    Returns:
        The process exit code: 0 on success, or the failing `TpError`'s code.
    """
    # With add_completion=False typer never registers its shells, so `source_<shell>` would answer
    # "Shell <shell> not supported" for every shell. Registering them is idempotent.
    completion_init()
    # Until the callback reconfigures it, loguru's default sink would print every debug line.
    configure_logging()
    args = hoist_global_flags(list(sys.argv[1:] if argv is None else argv))
    json_mode = json_requested(args, os.environ.get(JSON_ENV_VAR))
    try:
        return run_app(
            app,
            args,
            prog_name=PROG_NAME,
            on_usage_error=functools.partial(report_usage_error, json_mode=json_mode),
        )
    except TpError as exc:
        return report_error(exc, json_mode=json_mode)
    except SettingsError as exc:
        error = TpError(
            ErrorCode.E_VALIDATION, str(exc), hint="fix the variable or .plan/config.toml"
        )
        return report_error(error, json_mode=json_mode)


if __name__ == "__main__":
    sys.exit(main())
