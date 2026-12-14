"""Throwaway git repositories for tests: run git with a fixed identity, and build one on `main`.

A test using these hides the developer's git config (`hide_git_config`), so no hook, signing or
template reaches the repository, and gives the identity on every call, so it runs the same on any
machine.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
IDENTITY = ["-c", "user.name=Tester", "-c", "user.email=tester@example.invalid"]


def hide_git_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point git's global and system config at nothing."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))


def give_git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give commits `tp` itself makes an identity, with the developer's config hidden."""
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "tester@example.invalid")


def git(repo: Path, *args: str, check: bool = True) -> str:
    """Run git in `repo` and return its stripped stdout; fail the test if git fails and `check`."""
    executable = shutil.which("git")
    assert executable is not None
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [executable, *IDENTITY, "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(repo: Path, relative: str, text: str = "x\n") -> Path:
    """Write `text` to `repo/relative`, creating its directories; return the path."""
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def commit_all(repo: Path, message: str) -> str:
    """Stage everything and commit it; return the new HEAD."""
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def init_repo(repo: Path, ignore: str = "no-gitconfig\n") -> None:
    """Make `repo` a git repository on `main` with one commit of a `.gitignore` holding `ignore`."""
    git(repo, "init", "-q", "-b", "main")
    write(repo, ".gitignore", ignore)
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "chore: start")
