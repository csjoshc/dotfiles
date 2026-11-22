"""Real git for the tests that make their repositories under their own temp directory: one call (git), one
commit (commit), and the environment that keeps git there (kept_to). Each test's repositories are made by its
own fixtures."""

import subprocess
from pathlib import Path

import pytest

# What git reads of its caller that would point it at another repository (a hook's environment).
POINTERS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX")


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=where, check=True, capture_output=True, text=True).stdout.strip()


def commit(where: Path, name: str, text: str) -> str:
    (where / name).write_text(text)
    git(where, "add", name)
    git(where, "commit", "--quiet", "-m", f"write {name}")
    return git(where, "rev-parse", "HEAD")


def kept_to(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep git to `root`: no config or excludes of the user's, no repository above it, a fixed author."""
    for name in POINTERS:
        monkeypatch.delenv(name, raising=False)
    fixed = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(root), "HOME": str(root)}
    fixed |= {"XDG_CONFIG_HOME": str(root / ".config")}
    fixed |= {"GIT_AUTHOR_NAME": "A Writer", "GIT_AUTHOR_EMAIL": "writer@example.com", "GIT_AUTHOR_DATE": "2026-11-16T12:00:00Z"}
    fixed |= {"GIT_COMMITTER_NAME": "A Writer", "GIT_COMMITTER_EMAIL": "writer@example.com", "GIT_COMMITTER_DATE": "2026-11-16T12:00:00Z"}
    for name, value in fixed.items():
        monkeypatch.setenv(name, value)
