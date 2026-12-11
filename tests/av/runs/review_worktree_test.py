"""The review worktree of act/review.py (`.worktrees/review-<bead>`, detached at a pull request's head), on
the real repositories of `repos`: it is not the task's worktree and is on no branch, it is removed first
when an earlier review left one, and one holding changes is kept and named, never forced. git as the tests
call it is in tests/av/git_support.py.
"""

import sys
from pathlib import Path

from avlib import runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from avlib.act import press, review
from git_support import commit, git  # noqa: E402


def checkout(where: Path) -> dict:
    """What a worktree is at: its branch, its commit, and what git says of its files."""
    return {
        "branch": git(where, "symbolic-ref", "--short", "HEAD"),
        "commit": git(where, "rev-parse", "HEAD"),
        "status": git(where, "status", "--porcelain", "--untracked-files=all"),
    }


def _pull(repos, number: int) -> str:
    """A pull request's head: a commit origin holds under `refs/pull/<number>/head`, on no branch."""
    head = commit(repos.other, "review.txt", "review me\n")
    git(repos.other, "push", "--quiet", "origin", f"HEAD:refs/pull/{number}/head")
    return head


def test_the_reviewer_never_writes_to_the_tasks_worktree(repos):
    head = _pull(repos, 9)
    run = runs.make(repos.work, "t-9")
    assert isinstance(run, runs.Run)
    task, before = Path(run.worktree), None
    before = checkout(task)

    made = review.make(repos.work, "t-9", 9)

    worktree = repos.work / ".worktrees" / "review-t-9"
    assert made == worktree
    # Detached at the pull's head: `--abbrev-ref` says HEAD where a branch would say its name.
    assert git(worktree, "rev-parse", "HEAD") == head and git(worktree, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    # The reviewer works and commits there; the task's worktree is as it was.
    commit(worktree, "notes.txt", "the reviewer's notes\n")
    assert checkout(task) == before


@pytest.mark.slow
def test_a_dirty_review_worktree_is_kept_and_named(repos):
    head = _pull(repos, 7)
    worktree = repos.work / ".worktrees" / "review-t-7"
    assert review.make(repos.work, "t-7", 7) == worktree
    # An earlier review left changes behind: the next press starts nothing, and the answer names them.
    (worktree / "dirty.txt").write_text("left behind\n")

    again = review.make(repos.work, "t-7", 7)

    assert isinstance(again, runs.Refusal) and "dirty.txt" in again.said
    assert (worktree / "dirty.txt").read_text() == "left behind\n" and git(worktree, "rev-parse", "HEAD") == head
    # Removed first when clean: the next review gets a fresh worktree at the pull's head.
    (worktree / "dirty.txt").unlink()
    assert review.make(repos.work, "t-7", 7) == worktree and git(worktree, "rev-parse", "HEAD") == head


@pytest.mark.slow
def test_another_fetch_does_not_change_which_commit_gets_reviewed(repos, monkeypatch):
    head = _pull(repos, 7)
    run = press.call

    def interleaved(cwd, argv, timeout):
        result = run(cwd, argv, timeout)
        if argv[:2] == ["git", "fetch"]:
            git(cwd, "fetch", "origin", "main")
        return result

    monkeypatch.setattr(press, "call", interleaved)
    made = review.make(repos.work, "t-7", 7)
    assert isinstance(made, Path) and git(made, "rev-parse", "HEAD") == head
