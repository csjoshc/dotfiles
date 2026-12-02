"""act.merge's clean-up against real git: what a done merge leaves of a task's worktree and branches.

The repositories are made as fast_forward_test.py makes them, under the test's own temp directory: a bare
one as `origin`, a clone that stands in for GitHub's side of the merge, and the board's project, whose
task worktrees runs.make cuts. Only gh is replaced: its list and read of the pull (pulls._gh, pulls._view)
and its merge call, which merges the pull's branch into origin's main from the other clone, as GitHub
would. Every git call, the push that deletes the branch on origin included, is real and reaches only the
bare repository here. The tracker is FakeBd, as in act_support.py.

The fixture that makes all of it, `world`, is in conftest.py, and git as the tests call it in
tests/av/git_support.py.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import act

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from git_support import git  # noqa: E402

# Each test makes three repositories and a merge through real git: over a second.
pytestmark = pytest.mark.slow


def checkout(where: Path) -> dict:
    """What a checkout holds that a clean-up could change: its branch, its commit, what git says of its
    files (the untracked ones included) and the files themselves."""
    files = {str(p.relative_to(where)): p.read_text() for p in sorted(where.rglob("*")) if p.is_file() and ".git" not in p.parts}
    return {
        "branch": git(where, "symbolic-ref", "--short", "HEAD"),
        "commit": git(where, "rev-parse", "HEAD"),
        "status": git(where, "status", "--porcelain", "--untracked-files=all"),
        "files": {name: text for name, text in files.items() if not name.startswith((".worktrees/", ".agent-local/"))},
    }


def on_origin(world: SimpleNamespace, branch: str) -> str:
    return git(world.project, "ls-remote", "origin", f"refs/heads/{branch}")


def test_the_clean_up_leaves_nothing_of_the_task_behind(world: SimpleNamespace):
    project, worktree, branch = world.project, world.worktree, world.branch
    before = {"primary": checkout(project), "beside": checkout(world.beside)}

    answer = act.merge(project, world.task, 7, world.ticket)

    assert answer.done, answer.said
    assert f"The worktree at {worktree} was removed and its branch {branch} deleted." in answer.said
    assert f"The branch {branch} was deleted on origin." in answer.said
    # The worktree, the local branch and origin's branch are gone.
    assert not worktree.exists() and str(worktree) not in git(project, "worktree", "list", "--porcelain")
    assert git(project, "branch", "--list", branch) == "" and on_origin(world, branch) == ""
    # What merged is on origin's main.
    assert git(world.origin, "merge-base", "--is-ancestor", world.head, "main") == ""
    # The primary checkout is on another branch and was left alone, and the other worktree is as it was.
    assert f"The checkout at {project} was left alone: it is on notes, not main." in answer.said
    assert {"primary": checkout(project), "beside": checkout(world.beside)} == before
    assert git(project, "branch", "--list", world.beside_branch) != ""
    # The refresh the merge made closes the task.
    assert world.bd.beads[world.task]["status"] == "closed"


# def test_a_branch_pushed_again_after_the_merge_stays_on_origin(world: SimpleNamespace):
#     # Another commit reached origin's branch after the merge call: the pull's head is no longer its tip.
#     def pushed_again() -> None:
#         git(world.github, "fetch", "--quiet", "origin", world.branch)
#         git(world.github, "switch", "--quiet", "-c", "late", "FETCH_HEAD")
#         commit(world.github, "late.txt", "after the merge\n")
#         git(world.github, "push", "--quiet", "origin", f"late:{world.branch}")
#
#     world.after_merge = pushed_again
#
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#
#     assert answer.done
#     assert f"The branch {world.branch} was not deleted on origin: it holds commits pushed after the merge." in answer.said
#     tip = on_origin(world, world.branch).split()[0]
#     assert tip != world.head and git(world.github, "rev-parse", "late") == tip
