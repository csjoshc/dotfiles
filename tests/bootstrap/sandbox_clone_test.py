"""Each sandbox is a clone of one tree built per pytest process; a clone must not share state with it."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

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


# @pytest.mark.slow
# def test_a_clone_holds_what_git_add_would_commit_and_reads_clean(sandbox_base, tmp_path):
#     clone, git = sandbox_base.clone(tmp_path), sandbox_base.git
#     listed = git(REPO, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
#     assert git(clone.repo, "ls-files", "-z").split("\0")[:-1] == sorted(
#         rel for rel in listed if rel and os.path.lexists(REPO / rel))
#     assert git(clone.repo, "status", "--porcelain") == ""
#     assert git(clone.repo, "rev-list", "--count", "HEAD") == "1\n"


# @pytest.mark.slow
# def test_a_clone_of_a_bootstrapped_home_names_its_own_root_not_the_base(sandbox_base, tmp_path):
#     # What bootstrap.sh leaves in a home: absolute links and config text naming the tree, in both
#     # spellings (/var/folders/... and its realpath /private/var/folders/...), so the base sits behind an alias.
#     (tmp_path / "real").mkdir()
#     (tmp_path / "alias").symlink_to(tmp_path / "real")
#     base = sandbox_base.clone(tmp_path / "alias/base")
#     root, real = str(base.root), os.path.realpath(base.root)
#     assert root != real
#     home = base.root / "h"
#     (home / ".omp/agent").mkdir(parents=True)
#     (home / ".omp/agent/gate.ts").symlink_to(f"{real}/repo/skills/hooks/adapters/omp/merge-gate.ts")
#     (home / ".config").mkdir()
#     (home / ".config/nvim").symlink_to("../../repo/nvim")
#     config = f"[include]\n  path = {root}/repo/git/gitconfig\n  hook = {real}/guard/x\n"
#     (home / ".gitconfig").write_text(config)
#     os.utime(home / ".gitconfig", ns=(10**18, 10**18))
#
#     clone = base.clone(tmp_path / "clone")
#     croot, creal = str(clone.root), os.path.realpath(clone.root)
#     assert os.readlink(clone.root / "h/.omp/agent/gate.ts") == f"{creal}/repo/skills/hooks/adapters/omp/merge-gate.ts"
#     assert os.readlink(clone.root / "h/.config/nvim") == "../../repo/nvim"
#     assert (clone.root / "h/.gitconfig").read_text() == f"[include]\n  path = {croot}/repo/git/gitconfig\n  hook = {creal}/guard/x\n"
#     assert (clone.root / "h/.gitconfig").stat().st_mtime_ns == 10**18
#     assert (home / ".gitconfig").read_text() == config, "the base keeps its own paths"
#     assert os.readlink(home / ".omp/agent/gate.ts").startswith(real)


@pytest.mark.pure
def test_a_tree_is_built_once_per_run_however_many_callers_wait_on_it(build_once):
    builds = []
    ready = Barrier(3, timeout=5)

    def build(root: Path) -> None:
        builds.append(root)
        (root / "built").write_text("x\n")

    def acquire() -> Path:
        ready.wait()
        return build_once("concurrent-build", build)

    with ThreadPoolExecutor(3) as pool:
        trees = [pool.submit(acquire) for _ in range(3)]
        roots = [result.result() for result in trees]
    assert builds == [roots[0]]
    assert roots == [roots[0]] * len(roots)
    assert (roots[0] / "built").read_text() == "x\n"


@pytest.mark.pure
def test_a_failed_build_is_retried_not_reused(build_once):
    def broken(root: Path) -> None:
        (root / "half").write_text("x\n")
        raise RuntimeError("bootstrap failed")

    with pytest.raises(RuntimeError, match="bootstrap failed"):
        build_once("retry-build", broken)
    tree = build_once("retry-build", lambda root: (root / "whole").write_text("x\n"))
    assert sorted(p.name for p in tree.iterdir()) == ["whole"]
