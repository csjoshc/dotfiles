"""The fixture the runs tests share: the repositories a task's worktree is cut in (repos), each test's own copy
of the ones made once for its file (built). git as they call it is in tests/av/git_support.py."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from git_support import commit, git, kept_to


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, str]:
    """The repositories, made once: each test works in its own copy. `work` is on main one commit
    behind its origin, which is at `ahead`; they name their origin by a path from the checkout."""
    root = tmp_path_factory.mktemp("built")
    origin, other, work = root / "origin.git", root / "other", root / "work"
    with pytest.MonkeyPatch.context() as monkeypatch:
        kept_to(root, monkeypatch)
        git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
        git(root, "clone", "--quiet", str(origin), str(other))
        behind = commit(other, "page.txt", "first\n")
        git(other, "push", "--quiet", "origin", "main")
        git(root, "clone", "--quiet", str(origin), str(work))
        ahead = commit(other, "page.txt", "second\n")
        git(other, "push", "--quiet", "origin", "main")
        for clone in (other, work):
            git(clone, "remote", "set-url", "origin", "../origin.git")
    return root, behind, ahead


@pytest.fixture()
def repos(built: tuple[Path, str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    root, behind, ahead = built
    kept_to(tmp_path, monkeypatch)
    shutil.copytree(root, tmp_path / "repos", symlinks=True)
    return SimpleNamespace(work=tmp_path / "repos" / "work", other=tmp_path / "repos" / "other", behind=behind, ahead=ahead)
