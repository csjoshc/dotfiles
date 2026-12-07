"""teardown deletes a local branch only when it is the task's own.

A run record is bead metadata any local process can write, so one naming `main` or another branch
must not have the clean-up after a merge delete it: the branch the caller vouches for (`own`, the one
`make` names for the worktree when none is given) is the only one `git branch --delete` may name.
The same repositories as runs_test.py's, on the `repos` fixture of conftest.py, and git as they call
it in tests/av/git_support.py.
"""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from avlib import runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from git_support import git  # noqa: E402


def made(project: Path, bead: str) -> runs.Run:
    run = runs.make(project, bead)
    assert isinstance(run, runs.Run), run
    return run


def has_branch(where: Path, branch: str) -> bool:
    return subprocess.run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=where).returncode == 0


def test_teardown_keeps_a_branch_that_is_not_the_tasks(repos):
    run = made(repos.work, "t-1")
    git(repos.work, "branch", "their-branch")

    answer = runs.teardown(repos.work, replace(run, branch="their-branch"), delete_branch=True)

    assert (answer.removed, answer.branch_deleted) == (True, False)
    assert not Path(run.worktree).exists() and has_branch(repos.work, "their-branch")
    assert "their-branch" in answer.said and "task/t-1" in answer.said and "not the task's branch" in answer.said


@pytest.mark.slow
def test_teardown_deletes_the_branch_the_caller_vouches_for(repos):
    run = made(repos.work, "t-1")
    git(repos.work, "branch", "feature-branch")

    answer = runs.teardown(repos.work, replace(run, branch="feature-branch"), delete_branch=True, own="feature-branch")

    assert (answer.removed, answer.branch_deleted) == (True, True)
    assert not Path(run.worktree).exists() and not has_branch(repos.work, "feature-branch")
