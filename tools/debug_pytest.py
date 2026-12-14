"""Run pytest as a plain script, so a debugger that can only launch a `program` can debug tests.

The standalone DebugMCP CLI always sets debugpy's `program` to a file, which rules out the
`"module": "pytest"` launch the VS Code configurations use: debugpy refuses a launch that names
both. The `pytest` adapter in `.debugmcp.json` points `program` here instead and passes the test
file through as an argument.

`-n 0` goes before those arguments: addopts runs the suite in xdist workers, separate processes
the debugger never attaches to, so without it no breakpoint fires. A caller's own `-n` comes later
and still wins.
"""

import sys
from collections.abc import Callable, Sequence

import pytest

PytestMain = Callable[[list[str]], int]
# Run the tests in this process, where the debugger is, rather than in xdist workers.
IN_PROCESS = ["-n", "0"]


def main(argv: Sequence[str] | None = None, run: PytestMain = pytest.main) -> int:
    """Run pytest in-process with `argv`, defaulting to this process's arguments.

    Args:
        argv: The pytest arguments; defaults to the process arguments.
        run: The pytest entry point; replaced in tests.

    Returns:
        Pytest's exit code.
    """
    args = [*IN_PROCESS, *(sys.argv[1:] if argv is None else argv)]
    return int(run(args))


if __name__ == "__main__":
    sys.exit(main())
