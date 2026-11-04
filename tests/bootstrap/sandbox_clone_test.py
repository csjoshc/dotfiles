"""Each sandbox is a clone of one tree built per pytest process; a clone must not share state with it."""

import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.slow
def test_a_clone_starts_clean_whatever_an_earlier_clone_wrote(sandbox_base, tmp_path):
    git = sandbox_base.git
    built = (git(sandbox_base.repo, "rev-parse", "HEAD", "HEAD^{tree}"), sorted(os.listdir(sandbox_base.bin)))
    guard = (sandbox_base.bin / "cc-safety-net").resolve().read_text()
    first = sandbox_base.clone(tmp_path / "first")
    first.commit({"README.md": "changed\n"})
    (first.repo / "untracked").write_text("x\n")
    first.stub("gh", "exit 0")
    # Through the link harness/ resolves the guard package by, so an absolute link would reach the base.
    (first.bin / "cc-safety-net").resolve().write_text("changed\n")
    (first.apps / "Written.app").mkdir()

    second = sandbox_base.clone(tmp_path / "second")
    assert (second.repo / "README.md").read_bytes() == (REPO / "README.md").read_bytes()
    assert not (second.repo / "untracked").exists()
    assert sorted(os.listdir(second.bin)) == built[1]
    assert (second.bin / "cc-safety-net").resolve().read_text() == guard
    assert os.listdir(second.apps) == []
    assert git(second.repo, "rev-list", "--count", "HEAD") == "1\n"
    assert git(second.repo, "status", "--porcelain") == ""
    assert (git(sandbox_base.repo, "rev-parse", "HEAD", "HEAD^{tree}"), sorted(os.listdir(sandbox_base.bin))) == built
    root = second.root.resolve()
    links = [Path(d, n) for d, dirs, files in os.walk(root) for n in dirs + files if Path(d, n).is_symlink()]
    assert root / "bin/python3" in links
    assert [p for p in links if p != root / "bin/python3" and not p.resolve().is_relative_to(root)] == []


@pytest.mark.slow
def test_a_clone_holds_what_git_add_would_commit_and_reads_clean(sandbox_base, tmp_path):
    clone, git = sandbox_base.clone(tmp_path), sandbox_base.git
    listed = git(REPO, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    assert git(clone.repo, "ls-files", "-z").split("\0")[:-1] == sorted(
        rel for rel in listed if rel and os.path.lexists(REPO / rel))
    assert git(clone.repo, "status", "--porcelain") == ""
    assert git(clone.repo, "rev-list", "--count", "HEAD") == "1\n"
    assert (clone.repo / "skills/sync/skill-sources.json").read_text() == "[]\n"
