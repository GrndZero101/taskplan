"""Render the README's `tp ui` screenshots as SVG, from a throwaway demo set of projects.

Flow: `main` makes a temporary folder and calls `build_demo`, which registers four git-backed
projects (`_project`) and fills each with milestones, tasks, a runbook, a checkpoint, a question
and a cross-project wait through the real `tp` CLI (`_tp`). `render` then opens `TpApp` headless
over that registry and walks the tabs with Pilot (`_shoot` per tab), saving one SVG each into
`docs/images/`. Nothing on this machine is read: the registry, HOME and git identity are the demo's
own, and the clock is UTC.

Run from the repository root: `uv run python tools/tui_screenshots.py`.
"""

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from pathlib import Path

from textual.pilot import Pilot

from taskplan.registry import load_registry
from taskplan.tui.app import TpApp
from taskplan.tui.data import load_snapshot
from taskplan.waits import WaitReader

logger = logging.getLogger(__name__)

OUT = Path(__file__).resolve().parents[1] / "docs" / "images"
SIZE = (140, 34)
# Each shot: the keys pressed after the one before, and the file's name. Projects opens with the
# cursor on platform; webapp is three rows below it, past the product heading and billing.
SHOTS: tuple[tuple[tuple[str, ...], str], ...] = (
    ((), "tui-projects"),
    (("2",), "tui-mine"),
    (("down",), "tui-runbook"),
    (("1", "enter"), "tui-project"),
    (("1", "down", "down", "down", "U"), "tui-unlock"),
)
RUNBOOK = """Rotate the cluster's root CA before it expires on Jan 31.

### Steps

1. Issue the new root and check it:

   ```bash
   step certificate create "Demo Root CA" root.crt root.key --profile root-ca
   step certificate inspect root.crt --short
   ```

2. Roll it out to every node:

   ```bash
   kubectl -n cert-manager create secret tls root-ca --cert=root.crt --key=root.key
   kubectl rollout restart deploy -n cert-manager
   ```

3. Check a service presents a chain to the new root:

   ```bash
   curl -sv https://api.demo.internal/healthz 2>&1 | grep -i issuer
   ```
"""


@dataclass(frozen=True)
class Demo:
    """The demo's registry file, and the environment every `tp` run gets."""

    registry: Path
    env: dict[str, str]


def _tp(demo: Demo, root: Path, *args: str) -> dict:
    """Run `tp --json` in `root` and return its data.

    Returns:
        The `data` object of tp's reply, empty when it printed nothing.

    Raises:
        RuntimeError: When tp exits with anything but 0 or 3, naming the command and its output.
    """
    command = [sys.executable, "-m", "taskplan", "--json", *args]
    done = subprocess.run(
        command, cwd=root, env=demo.env, capture_output=True, text=True, check=False
    )
    if done.returncode not in {0, 3}:
        message = f"tp {' '.join(args)} failed in {root.name}: {done.stdout}{done.stderr}"
        raise RuntimeError(message)
    return json.loads(done.stdout).get("data", {}) if done.stdout.strip() else {}


def _git(demo: Demo, root: Path, *args: str) -> None:
    """Run git in `root` as the demo's identity."""
    identity = [
        "-c",
        "user.name=demo",
        "-c",
        "user.email=demo@example.com",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run(
        ["git", *identity, *args], cwd=root, env=demo.env, check=True, capture_output=True
    )


def _project(demo: Demo, base: Path, name: str, group: str) -> Path:
    """Create, register and commit an empty project.

    Returns:
        The project's root.
    """
    root = base / name
    root.mkdir(parents=True)
    _git(demo, root, "init", "-q", "-b", "main")
    _tp(demo, root, "init", "--register", name, "--group", group)
    _git(demo, root, "add", "-A")
    _git(demo, root, "commit", "-qm", "chore: plan")
    return root


def _add(demo: Demo, root: Path, *args: str) -> str:
    """Add a task.

    Returns:
        The new task's id.
    """
    return str(_tp(demo, root, "task", "add", *args)["id"])


def _finish(demo: Demo, root: Path, task_id: str) -> None:
    """Start and close a task whose verify passes."""
    _tp(demo, root, "task", "start", task_id)
    _tp(demo, root, "task", "done", task_id)


def _commit(demo: Demo, root: Path) -> None:
    """Commit the project's plan, so other projects' waits can read it on main."""
    _git(demo, root, "add", "-A")
    _git(demo, root, "commit", "-qm", "chore: plan")


def _platform(demo: Demo, base: Path) -> None:
    """Infra: a cluster milestone with a runbook and a checkpoint waiting on the owner."""
    root = _project(demo, base, "platform", "infra")
    milestone = _add(demo, root, "Cluster ready for launch", "--kind", "milestone")
    for title in ("Provision the node pool", "Install cert-manager", "Wire up ingress"):
        _finish(demo, root, _add(demo, root, title, "--parent", milestone, "--verify", "true"))
    _add(
        demo,
        root,
        "Rotate the root CA",
        "--parent",
        milestone,
        "--owner",
        "human",
        "--desc",
        RUNBOOK,
    )
    _add(
        demo, root, "Owner: approve the network plan", "--kind", "checkpoint", "--parent", milestone
    )
    _add(demo, root, "Load-test the ingress", "--parent", milestone, "--verify", "true")
    _tp(demo, root, "plan", "focus", milestone)
    _commit(demo, root)


def _api(demo: Demo, base: Path) -> None:
    """Services: v2 endpoints under way, with a question for the owner."""
    root = _project(demo, base, "api", "services")
    milestone = _add(demo, root, "v2 endpoints", "--kind", "milestone")
    for title in ("Session model", "Pagination on every list"):
        _finish(demo, root, _add(demo, root, title, "--parent", milestone, "--verify", "true"))
    limit = _add(demo, root, "Rate limiting per API key", "--parent", milestone, "--verify", "true")
    _tp(demo, root, "task", "start", limit)
    asked = _add(demo, root, "Deprecate the v1 routes", "--parent", milestone, "--verify", "true")
    _tp(demo, root, "question", "ask", asked, "Keep v1 for 90 days or 30?")
    _add(demo, root, "OpenAPI spec for v2", "--parent", milestone, "--verify", "true")
    _tp(demo, root, "plan", "focus", milestone)
    _commit(demo, root)


def _webapp(demo: Demo, base: Path) -> None:
    """Product: the launch milestone, waiting on platform and api."""
    root = _project(demo, base, "webapp", "product")
    milestone = _add(demo, root, "Public launch", "--kind", "milestone")
    for title in ("Sign-in flow", "Billing page"):
        _finish(demo, root, _add(demo, root, title, "--parent", milestone, "--verify", "true"))
    waits = ("--wait", "platform:M-0001", "--wait", "api:M-0001")
    _add(demo, root, "Ship to production", "--parent", milestone, "--verify", "true", *waits)
    _add(demo, root, "Owner: go/no-go for launch", "--kind", "checkpoint", "--parent", milestone)
    _tp(demo, root, "plan", "focus", milestone)
    _commit(demo, root)


def _billing(demo: Demo, base: Path) -> None:
    """Product: a project with nothing open."""
    root = _project(demo, base, "billing", "product")
    milestone = _add(demo, root, "Invoices as PDF", "--kind", "milestone")
    for title in ("Render the invoice", "Email it monthly"):
        _finish(demo, root, _add(demo, root, title, "--parent", milestone, "--verify", "true"))
    _commit(demo, root)


# What a process needs to start at all: PATH everywhere, and on Windows the system folders and the
# temp folder. Nothing else of this machine's environment reaches the demo.
PASSED_THROUGH = ("PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP")


def _passed_through(environ: Mapping[str, str]) -> dict[str, str]:
    """Pick the variables a subprocess needs to start.

    Returns:
        Those of `PASSED_THROUGH` that `environ` sets, and no others.
    """
    return {name: environ[name] for name in PASSED_THROUGH if name in environ}


def build_demo(base: Path) -> Demo:
    """Build the demo projects under `base`, registered in a registry of their own.

    Args:
        base: An empty folder to build in.

    Returns:
        The demo's registry and the environment its `tp` runs use.
    """
    home = base / ".home"
    home.mkdir(parents=True, exist_ok=True)
    registry = home / "tp-projects.toml"
    env = _passed_through(os.environ)
    env |= {
        "USERPROFILE": str(home),
        "HOME": str(home),
        "TZ": "UTC",
        "TP_REGISTRY": str(registry),
        "TP_ACTOR": "demo",
        "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    demo = Demo(registry, env)
    for build in (_platform, _api, _webapp, _billing):
        build(demo, base)
    return demo


def _tidy(svg: Path) -> None:
    """Strip each line's trailing whitespace, as the gate's hook would; every line ends on a tag."""
    lines = svg.read_text(encoding="utf-8").splitlines()
    svg.write_text("\n".join(line.rstrip() for line in lines) + "\n", encoding="utf-8")


async def _shoot(pilot: Pilot, keys: tuple[str, ...], out: Path, name: str) -> None:
    """Press `keys`, let the screen settle, and save it as `out`/`name`.svg."""
    for key in keys:
        await pilot.press(key)
        await pilot.pause()
    await pilot.pause(0.3)
    pilot.app.save_screenshot(f"{name}.svg", str(out))
    _tidy(out / f"{name}.svg")
    logger.info("wrote %s", out / f"{name}.svg")


@contextlib.contextmanager
def _environment(env: Mapping[str, str]) -> Generator[None]:
    """Run the block with `env` laid over the environment, then put the caller's back exactly.

    `TpApp` reads cross-project waits through `TP_REGISTRY`, which only the environment carries.
    """
    saved = dict(os.environ)
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


async def render(demo: Demo, out: Path = OUT) -> list[Path]:
    """Open `tp ui` headless over the demo and save a screenshot of each tab.

    Args:
        demo: The demo built by `build_demo`.
        out: The folder the SVGs go in; the README's `docs/images/` by default.

    Returns:
        The SVG files written, one per shot.
    """
    out.mkdir(parents=True, exist_ok=True)
    with _environment(demo.env):
        registry = load_registry(demo.registry)
        app = TpApp(load_snapshot(frozenset(), registry, WaitReader()), registry)
        async with app.run_test(size=SIZE) as pilot:
            for keys, name in SHOTS:
                await _shoot(pilot, keys, out, name)
    return [out / f"{name}.svg" for _keys, name in SHOTS]


def main(base: Path | None = None) -> int:
    """Build the demo in `base`, render the screenshots, then remove the demo.

    The detail pane shows each project's root, so the demo lives at a short fixed path,
    `<temp>/demo`, rather than a random one; an existing folder there is left alone.

    Args:
        base: Where to build the demo; `<temp>/demo` when None.

    Returns:
        The exit code: 0 once every screenshot is written, 1 when `base` already exists.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    folder = base if base is not None else Path(tempfile.gettempdir()) / "demo"
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        logger.exception("%s exists; remove it or pass another folder for the demo", folder)
        return 1
    try:
        demo = build_demo(folder)
        asyncio.run(render(demo))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
