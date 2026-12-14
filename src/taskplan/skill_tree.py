"""The skill as a tree of files: what this `tp` ships, and how an installed copy compares with it.

The skill is a directory shipped in the wheel, `taskplan/assets/skill/`: `SKILL.md` at its top,
reference files beneath. `shipped_skill` reads the whole tree into a mapping of POSIX relative path
to text, which every other step takes as its picture of the skill:

- installing (`claude_setup`) writes each entry under the target directory, then, when replacing a
  copy, deletes the `stray_files` the mapping does not name and calls `prune_empty_dirs`;
- `tree_matches` is the staleness test (`skill_scope.skill_is_stale`): every entry present with
  the same text, and nothing else;
- `remove_tree` deletes a copy outright (`skill_scope.remove_project_skill`).

`entry_path` turns a mapping key into a path under a directory, on any platform.
"""

import shutil
from collections.abc import Mapping
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

SKILL_ENTRY = "SKILL.md"


def _packaged_skill() -> Traversable:
    """Return the skill directory shipped in the `taskplan` package."""
    return resources.files("taskplan") / "assets" / "skill"


def shipped_skill(source: Traversable | None = None) -> dict[str, str]:
    """Return every file of the skill tree, keyed by its POSIX path relative to the tree's top.

    Args:
        source: The tree to read; the one packaged with this `tp` when `None`. Tests pass a
            directory of their own.

    Returns:
        Each file's text by relative path, such as `SKILL.md` or `reference/git.md`, sorted.
    """
    top = source if source is not None else _packaged_skill()
    files: dict[str, str] = {}
    pending: list[tuple[str, Traversable]] = [("", top)]
    while pending:
        prefix, folder = pending.pop()
        for entry in folder.iterdir():
            name = prefix + entry.name
            if entry.is_dir():
                pending.append((f"{name}/", entry))
            else:
                files[name] = entry.read_text(encoding="utf-8")
    return dict(sorted(files.items()))


def entry_path(directory: Path, name: str) -> Path:
    """Return where the tree entry `name` goes under `directory`.

    Args:
        directory: The installed copy's top directory.
        name: A POSIX relative path from `shipped_skill`.

    Returns:
        The file's path under `directory`.
    """
    return directory.joinpath(*name.split("/"))


def installed_files(directory: Path) -> list[Path]:
    """Return every file under `directory`, at any depth; none when it does not exist.

    They are sorted as `shipped_skill` sorts its keys, by relative POSIX path with case counting,
    rather than as `Path` sorts, which ignores case on Windows.

    Args:
        directory: The installed copy's top directory.

    Returns:
        The files' paths.
    """
    if not directory.is_dir():
        return []
    named: list[tuple[str, Path]] = []
    for path in directory.rglob("*"):
        if path.is_file():
            named.append((path.relative_to(directory).as_posix(), path))
    named.sort()
    return [path for _, path in named]


def stray_files(directory: Path, files: Mapping[str, str]) -> list[Path]:
    """Return the files under `directory` that the tree `files` does not name.

    Args:
        directory: The installed copy's top directory.
        files: The tree, as `shipped_skill` returns it.

    Returns:
        The paths of the files no longer shipped, sorted.
    """
    stray: list[Path] = []
    for path in installed_files(directory):
        if path.relative_to(directory).as_posix() not in files:
            stray.append(path)
    return stray


def tree_matches(directory: Path, files: Mapping[str, str]) -> bool:
    """Return True when `directory` holds exactly the tree `files`: same files, same text.

    Args:
        directory: The installed copy's top directory.
        files: The tree, as `shipped_skill` returns it.

    Returns:
        `False` when a file differs or is missing, or a file the tree does not name is present.
    """
    for name, text in files.items():
        path = entry_path(directory, name)
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            return False
    return not stray_files(directory, files)


def prune_empty_dirs(directory: Path) -> None:
    """Delete every empty directory below `directory`, deepest first; keep `directory` itself.

    Args:
        directory: The installed copy's top directory.
    """
    below = [path for path in directory.rglob("*") if path.is_dir()]
    # A child sorts after its parent, so the reverse order empties children first.
    for path in sorted(below, reverse=True):
        if not any(path.iterdir()):
            path.rmdir()


def remove_tree(directory: Path) -> list[Path]:
    """Delete `directory` and everything in it.

    Args:
        directory: The installed copy's top directory.

    Returns:
        The files that were deleted, sorted; none when the directory did not exist.
    """
    if not directory.is_dir():
        return []
    removed = installed_files(directory)
    shutil.rmtree(directory)
    return removed
