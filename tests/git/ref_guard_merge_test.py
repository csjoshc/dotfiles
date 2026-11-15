"""bin/guard/protect-refs.sh on a merge or pull: unreviewed work is refused before git writes the tree.

A throwaway HOME with the real guard linked and the real template, a local repo standing in for the
remote, and a clone of it; the real ~/.config/git is never read and nothing leaves the temp dir.
"""

import os
import subprocess
from pathlib import Path

import pytest

# Real git hooks on every ref update: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parents[2]
# For setup calls no assertion reads; the guard would run on each of their ref updates.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")
REVIEWED, UNREVIEWED = "reviewed\n", "unreviewed\n"


class Clone:
    """`work` is a clone of `remote` on main, level with origin/main, with unreviewed work on feat."""

    def __init__(self, tmp: Path, *, diverged: bool = False, conflict: bool = False):
        home = tmp / "home"
        (home / ".config/git").mkdir(parents=True)
        (home / ".config/git/protect-refs").symlink_to(REPO / "bin/guard/protect-refs.sh")
        (home / ".gitconfig").write_text(
            f'[user]\n\tname = t\n\temail = t@example.com\n[init]\n\ttemplateDir = "{REPO / "git/template"}"\n')
        # The root conftest.py strips the caller's git config and repo pointers.
        self.env = {**os.environ, "HOME": str(home)}
        self.remote, self.work = tmp / "remote", tmp / "work"
        self.setup("init", "-q", "-b", "main", str(self.remote), cwd=tmp)
        self.commit(self.remote, "base", conf=REVIEWED, shared="a\nb\nc\n")
        self.setup("clone", "-q", str(self.remote), str(self.work), cwd=tmp)
        self.setup("switch", "-q", "-c", "feat", cwd=self.work)
        self.commit(self.work, "feat", conf=UNREVIEWED, added="new\n", **({"shared": "a\nFEAT\nc\n"} if conflict else {}))
        self.setup("switch", "-q", "main", cwd=self.work)
        if diverged:  # main gains a reviewed commit feat does not have, so a merge is no fast-forward
            self.land_on_remote("main side", shared="a\nMAIN\nc\n")
            self.setup("pull", "-q", "--ff-only", cwd=self.work)

    def setup(self, *args: str, cwd: Path) -> None:
        result = subprocess.run(["git", "-C", str(cwd), *NO_HOOKS, *args], env=self.env, capture_output=True,
                                text=True, timeout=60)
        assert result.returncode == 0, result.stderr

    def commit(self, repo: Path, message: str, **files: str) -> None:
        for name, text in files.items():
            (repo / name).write_text(text)
        self.setup("add", "-A", cwd=repo)
        self.setup("commit", "-q", "-m", message, cwd=repo)

    def land_on_remote(self, message: str, **files: str) -> None:
        self.commit(self.remote, message, **files)

    def git(self, *args: str, **env: str) -> tuple[int, str]:
        """A git call in the clone with the hooks on."""
        result = subprocess.run(["git", "-C", str(self.work), *args], env={**self.env, **env}, capture_output=True,
                                text=True, timeout=60)
        return result.returncode, result.stdout + result.stderr

    def untouched(self) -> bool:
        """The clone is as it was: main level with origin/main, a clean tree, nothing in progress."""
        level = self.git("rev-parse", "main")[1] == self.git("rev-parse", "origin/main")[1]
        clean = self.git("status", "--porcelain")[1] == ""
        return level and clean and (self.work / "conf").read_text() == REVIEWED and not self.in_progress()

    def in_progress(self) -> list[str]:
        return [name for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
                if (self.work / ".git" / name).exists()]


@pytest.mark.parametrize(("layout", "command"), [
    ({}, ["merge", "feat"]),
    ({}, ["merge", "--squash", "feat"]),
    ({"diverged": True}, ["merge", "-m", "m", "feat"]),
    ({"diverged": True, "conflict": True}, ["merge", "-m", "m", "feat"]),
    ({}, ["pull", "--no-rebase", ".", "feat"]),
], ids=["fast-forward", "squash", "true-merge", "conflict", "pull-unreviewed"])
def test_unreviewed_work_is_refused_on_main_before_the_tree_changes(tmp_path: Path, layout: dict, command: list[str]):
    clone = Clone(tmp_path, **layout)
    rc, out = clone.git(*command)
    assert rc != 0 and "BLOCKED [ref-guard]" in out, out
    assert clone.untouched(), clone.git("status", "--short")[1] + str(clone.in_progress())


@pytest.mark.parametrize("command", [
    ["pull", "--no-rebase"], ["pull", "--ff-only"], ["pull", "--rebase"], ["merge", "origin/main"],
], ids=["pull-merge", "pull-ff-only", "pull-rebase", "merge-remote-branch"])
def test_a_reviewed_update_still_reaches_main(tmp_path: Path, command: list[str]):
    # red-first: exempt preservation; the early check must not refuse what the remote already has
    clone = Clone(tmp_path)
    clone.land_on_remote("reviewed again", conf="reviewed again\n")
    if command[0] == "merge":
        assert clone.git("fetch", "-q")[0] == 0
    rc, out = clone.git(*command)
    assert rc == 0, out
    assert (clone.work / "conf").read_text() == "reviewed again\n"


def test_a_merge_on_a_feature_branch_is_not_checked(tmp_path: Path):
    # red-first: exempt preservation; only protected branches are fenced
    clone = Clone(tmp_path)
    assert clone.git("switch", "-q", "-c", "other")[0] == 0
    rc, out = clone.git("merge", "feat")
    assert rc == 0, out
    assert (clone.work / "conf").read_text() == UNREVIEWED


def test_a_refused_cherry_pick_names_its_own_abort(tmp_path: Path):
    clone = Clone(tmp_path)
    rc, out = clone.git("cherry-pick", "feat")
    assert rc != 0 and "BLOCKED [ref-guard]" in out, out
    assert "git cherry-pick --abort" in out and "git merge --abort" not in out, out
    assert clone.git("cherry-pick", "--abort")[0] == 0
    assert clone.untouched()


def test_a_refused_commit_gets_no_abort_advice(tmp_path: Path):
    clone = Clone(tmp_path)
    rc, out = clone.git("commit", "--allow-empty", "-m", "unreviewed")
    assert rc != 0 and "BLOCKED [ref-guard]" in out, out
    assert "--abort" not in out, out


def test_a_merge_the_early_check_cannot_read_is_still_refused_and_abortable(tmp_path: Path):
    # red-first: exempt preservation; a caller's own reflog action hides the merge, and the branch check still holds
    clone = Clone(tmp_path, diverged=True)
    rc, out = clone.git("merge", "-m", "m", "feat", GIT_REFLOG_ACTION="some tool")
    assert rc != 0 and "git merge --abort" in out, out
    assert clone.git("merge", "--abort")[0] == 0
    assert clone.untouched()


def test_a_refused_rebase_names_its_own_abort(tmp_path: Path):
    clone = Clone(tmp_path)
    rc, out = clone.git("rebase", "feat")
    assert rc != 0 and "git rebase --abort" in out, out
    assert clone.git("rebase", "--abort")[0] == 0
    assert clone.untouched()
