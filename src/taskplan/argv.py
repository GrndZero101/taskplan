"""Let the global flags appear anywhere on the command line, not only before the command.

typer parses a callback's options only before the command name, so `tp task next --json` would be
"No such option". `hoist_global_flags` moves the global flags to the front before typer sees the
arguments. Everything after a literal `--` is left alone, so a title such as `--json` can still
be passed as `tp task add -- --json`.
"""

GLOBAL_SWITCHES = frozenset({
    "--json",
    "--no-json",
    "--quiet",
    "--no-quiet",
    "-q",
    "--verbose",
    "--no-verbose",
    "--lines",
    "--no-lines",
    "--full",
    "--no-full",
    "-v",
})
GLOBAL_VALUED = frozenset({"--root", "--project", "--icons"})
END_OF_OPTIONS = "--"
JSON_ON = frozenset({"--json"})
JSON_OFF = frozenset({"--no-json"})
QUIET_ON = frozenset({"--quiet", "-q"})
QUIET_OFF = frozenset({"--no-quiet"})


def hoist_global_flags(argv: list[str]) -> list[str]:
    """Return `argv` with every global flag, and the values of the valued ones, moved to the front.

    Args:
        argv: The command line, without the program name.

    Returns:
        The same arguments, global flags first; nothing after `--` is moved.
    """
    hoisted: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == END_OF_OPTIONS:
            rest.extend(argv[index:])
            break
        if arg in GLOBAL_SWITCHES or (arg.split("=", 1)[0] in GLOBAL_VALUED and "=" in arg):
            hoisted.append(arg)
        elif arg in GLOBAL_VALUED and index + 1 < len(argv):
            hoisted.extend(argv[index : index + 2])
            index += 1
        else:
            rest.append(arg)
        index += 1
    return hoisted + rest


def _last_flag(argv: list[str], on: frozenset[str], off: frozenset[str]) -> bool | None:
    """Return True or False for the last of `on` or `off` before `--`, or None for neither."""
    flag: bool | None = None
    for arg in argv:
        if arg == END_OF_OPTIONS:
            break
        if arg in on:
            flag = True
        elif arg in off:
            flag = False
    return flag


def json_requested(argv: list[str], env_value: str | None) -> bool:
    """Return True when the run asked for JSON.

    The last `--json`/`--no-json` decides. Without one, an explicit `--quiet` means plain output
    even when `TP_JSON` is set, since a flag outranks a variable. Otherwise `TP_JSON` decides.

    Args:
        argv: The command line, without the program name.
        env_value: The value of `TP_JSON`, or None when unset.

    Returns:
        True when output should be JSON.
    """
    flag = _last_flag(argv, JSON_ON, JSON_OFF)
    if flag is not None:
        return flag
    if _last_flag(argv, QUIET_ON, QUIET_OFF):
        return False
    return (env_value or "").strip().lower() in {"1", "true", "yes", "on"}
