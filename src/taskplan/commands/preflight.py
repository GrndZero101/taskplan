"""`tp store preflight`: run the preconditions a step needs, and report each (exit 1 if any fails)."""

import dataclasses

import typer
from rich.text import Text

from ..options import Runtime, runtime
from ..preflight import Check, PreflightPolicy, preflight_failure, run_preflight
from ..verify_output import OutputMode


def preflight_policy(rt: Runtime) -> PreflightPolicy:
    """Return the preflight settings.

    Args:
        rt: The command's runtime, holding the settings.

    Returns:
        The policy `tp store preflight` runs under.
    """
    settings = rt.settings
    return PreflightPolicy(
        main_ref=settings.main_ref,
        allow_main=settings.preflight_allow_main,
        commands=tuple(settings.preflight),
        shell=settings.verify_shell,
        timeout=settings.verify_timeout,
        output=OutputMode(settings.verify_output),
    )


def _human(checks: list[Check]) -> Text:
    """Return one line per check: ok or FAIL, its name and detail."""
    text = Text()
    for check in checks:
        text.append("ok   " if check.ok else "FAIL ", style="green" if check.ok else "bold red")
        text.append(f"{check.name}: {check.detail}\n")
    return text


def preflight_command(ctx: typer.Context) -> None:
    """Check the preconditions: a git repository, a clean tree, not on main_ref, and preflight."""
    rt = runtime(ctx)
    store = rt.store()
    checks = run_preflight(store.paths, preflight_policy(rt))
    failure = preflight_failure(checks)
    if failure is not None:
        if not rt.emitter.json_mode:
            rt.emitter.ok(None, _human(checks))
        raise failure
    data = {"checks": [dataclasses.asdict(check) for check in checks]}
    rt.emitter.ok(data, _human(checks), brief="ok")
