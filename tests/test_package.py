"""The package imports and declares its own name, and its wheel ships the files `tp` installs."""

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

import taskplan

PROJECT = Path(__file__).resolve().parents[1]
SKILL_TREE = PROJECT / "src" / "taskplan" / "assets" / "skill"


def test_package_imports_under_its_own_name() -> None:
    assert taskplan.__name__ == "taskplan"


def _build_wheel(out_dir: Path) -> Path:
    """Build the project's wheel into `out_dir`, offline, and return its path."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH, so the wheel cannot be built")
    command = [uv, "build", str(PROJECT), "--wheel", "--offline", "--quiet", "--out-dir"]
    argv = [*command, str(out_dir)]
    subprocess.run(argv, check=True, capture_output=True, timeout=120)  # noqa: S603 - fixed argv
    (wheel,) = out_dir.glob("taskplan-*.whl")
    return wheel


def test_the_wheel_holds_the_whole_skill_tree(tmp_path: Path) -> None:
    wheel = _build_wheel(tmp_path / "dist")
    with zipfile.ZipFile(wheel) as archive:
        entries = archive.infolist()
    prefix = "taskplan/assets/skill/"
    shipped: list[str] = []
    for entry in entries:
        if entry.filename.startswith(prefix) and not entry.is_dir():
            shipped.append(entry.filename.removeprefix(prefix))
    shipped.sort()
    on_disk = sorted(
        path.relative_to(SKILL_TREE).as_posix() for path in SKILL_TREE.rglob("*") if path.is_file()
    )
    assert "SKILL.md" in on_disk
    assert "reference/reconcile.md" in on_disk, "the references sit beside the core"
    assert shipped == on_disk
