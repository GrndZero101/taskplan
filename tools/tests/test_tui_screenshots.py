"""The README's screenshot tool: a demo built from scratch, and one SVG per shot, naming no real path."""

import asyncio
import os
from pathlib import Path

from tui_screenshots import SHOTS, build_demo, render


def test_every_shot_is_written_and_names_only_the_demo(tmp_path: Path) -> None:
    home = str(Path.home())
    environ = dict(os.environ)
    demo = build_demo(tmp_path / "demo")
    written = asyncio.run(render(demo, tmp_path / "out"))
    assert [path.name for path in written] == [f"{name}.svg" for _keys, name in SHOTS]
    for path in written:
        text = path.read_text(encoding="utf-8")
        assert "<svg" in text
        assert home not in text, f"{path.name} shows this machine's home folder"
    unlock = (tmp_path / "out" / "tui-unlock.svg").read_text(encoding="utf-8")
    assert "webapp:M-0001" in unlock
    assert "platform:T-0004" in unlock
    assert dict(os.environ) == environ, "rendering changed this process's environment"
