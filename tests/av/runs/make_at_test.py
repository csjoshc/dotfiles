"""runs.make_at: the worktree of a plan, at the path and on the branch the plan names.

It is made new at what origin's default branch holds, or used as it is when it is there on that
branch already. A path that is not directly under the project's `.worktrees`, a worktree there on
another branch, and origin's default branch, in any case of its letters, are refused, with nothing
made. So is a path that is, or is reached through, a symbolic link, which would stand for the
primary checkout or a folder outside the project; a teardown follows no such link either. The same
repositories as runs_test.py's, on the `repos` fixture of conftest.py, and git as they call it in
tests/av/git_support.py.
"""

import subprocess
import sys
from pathlib import Path

from avlib import runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from git_support import git  # noqa: E402

BRANCH = "csjoshc/plan-x"


def worktrees(project: Path) -> list[str]:
    """The worktrees git lists for the project, the primary checkout first."""
    listed = git(project, "worktree", "list", "--porcelain").splitlines()
    return [line.removeprefix("worktree ") for line in listed if line.startswith("worktree ")]


def branches(project: Path) -> list[str]:
    return git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()


def test_make_at_makes_the_worktree_on_the_branch_from_origins_default(repos):
    worktree = repos.work / ".worktrees" / "plan-x"
    before = git(repos.work, "rev-parse", "HEAD")

    run = runs.make_at(repos.work, worktree, BRANCH)

    assert run == runs.Run(str(worktree), BRANCH, "main", "", "")
    # Fresh from origin, which was fetched first: the primary checkout is a commit behind it, and stays there.
    assert git(worktree, "symbolic-ref", "--short", "HEAD") == BRANCH and git(worktree, "rev-parse", "HEAD") == repos.ahead
    assert git(worktree, "status", "--porcelain", "--untracked-files=all") == ""
    assert git(repos.work, "rev-parse", "HEAD") == before == repos.behind
    # The branch is pushed as its own: it follows no branch of origin's.
    upstream = subprocess.run(["git", "rev-parse", "--abbrev-ref", f"{BRANCH}@{{upstream}}"], cwd=repos.work, capture_output=True)
    assert upstream.returncode != 0


# def test_make_at_uses_a_worktree_already_on_the_branch(repos):
#     worktree = repos.work / ".worktrees" / "plan-x"
#     first = runs.make_at(repos.work, worktree, BRANCH)
#     assert isinstance(first, runs.Run), first
#     landed = commit(worktree, "ticket.txt", "landed by the drive\n")
#     listed = worktrees(repos.work)
#
#     again = runs.make_at(repos.work, worktree, BRANCH)
#
#     # The same run, and nothing made or moved: the commit the drive landed there is still its tip.
#     assert again == first
#     assert worktrees(repos.work) == listed and len(listed) == 2
#     assert git(worktree, "rev-parse", "HEAD") == landed and git(worktree, "symbolic-ref", "--short", "HEAD") == BRANCH


def refused(answer: runs.Run | runs.Refusal) -> str:
    """Why `make_at` made nothing."""
    assert isinstance(answer, runs.Refusal), answer
    return answer.said


# def test_make_at_refuses_a_worktree_or_a_branch_that_is_not_a_plans(repos):
#     there = repos.work / ".worktrees" / "plan-x"
#     assert isinstance(runs.make_at(repos.work, there, "csjoshc/another"), runs.Run)
#     (repos.work / ".worktrees" / "folder").mkdir()
#     before = (worktrees(repos.work), branches(repos.work), git(there, "rev-parse", "HEAD"))
#
#     said = {
#         "on another branch": refused(runs.make_at(repos.work, there, BRANCH)),
#         "no worktree of the project": refused(runs.make_at(repos.work, repos.work / ".worktrees" / "folder", BRANCH)),
#         "outside .worktrees": refused(runs.make_at(repos.work, repos.work.parent / "elsewhere", BRANCH)),
#         "below .worktrees": refused(runs.make_at(repos.work, repos.work / ".worktrees" / "a" / "b", BRANCH)),
#         "the project itself": refused(runs.make_at(repos.work, repos.work, BRANCH)),
#         "not absolute": refused(runs.make_at(repos.work, Path(".worktrees/plan-y"), BRANCH)),
#         "the default branch": refused(runs.make_at(repos.work, repos.work / ".worktrees" / "plan-y", "main")),
#         "a flag": refused(runs.make_at(repos.work, repos.work / ".worktrees" / "plan-y", "--detach")),
#     }
#
#     assert "csjoshc/another" in said["on another branch"] and BRANCH in said["on another branch"]
#     assert "origin's default branch" in said["the default branch"]
#     # Nothing was made, moved or removed.
#     assert (worktrees(repos.work), branches(repos.work), git(there, "rev-parse", "HEAD")) == before
#     assert not (repos.work.parent / "elsewhere").exists() and not (repos.work / ".worktrees" / "plan-y").exists()


# def test_make_at_refuses_the_default_branch_in_another_case(repos):
#     project, worktree = repos.work, repos.work / ".worktrees" / "plan-x"
#     # A file system that ignores letter case holds a branch `Main` as main. After a gc main is in packed-refs
#     # alone, so no file of that name stands in git's way: it makes the branch, and reads main from it.
#     git(project, "pack-refs", "--all")
#     before = (worktrees(project), branches(project), git(project, "rev-parse", "refs/heads/main"))
#
#     for spelled in ("Main", "MAIN"):
#         assert refused(runs.make_at(project, worktree, spelled)) == f"{spelled} is origin's default branch: no plan's worktree is on it"
#
#     # Nothing was made, and main is the one branch here, where it was.
#     assert (worktrees(project), branches(project), git(project, "rev-parse", "refs/heads/main")) == before
#     assert not worktree.exists()


def linked(repos) -> tuple[Path, Path]:
    """The project with its primary checkout on a branch of its own, `notes`, and a worktree of its own
    outside `.worktrees`, on `csjoshc/outside`: (the project's worktrees directory, that worktree)."""
    home, outside = repos.work / ".worktrees", repos.work.parent / "outside"
    home.mkdir()
    git(repos.work, "switch", "--quiet", "-c", "notes")
    git(repos.work, "worktree", "add", "--quiet", "-b", "csjoshc/outside", str(outside))
    return home, outside


# def test_make_at_refuses_a_worktree_that_is_a_link(repos):
#     project = repos.work
#     home, outside = linked(repos)
#     # Each link stands where a plan's worktree would, on the branch the plan names: by it the plan's
#     # worktree would be the primary checkout, or a worktree outside the project's worktrees directory.
#     (home / "primary").symlink_to(project)
#     (home / "outside").symlink_to(outside)
#     (home / "nowhere").symlink_to(project.parent / "absent")
#     (home / "itself").symlink_to("itself")
#     (project.parent / "alias").symlink_to(home)
#     before = (worktrees(project), branches(project))
#
#     for link, branch in (("primary", "notes"), ("outside", "csjoshc/outside"), ("nowhere", BRANCH), ("itself", BRANCH)):
#         assert refused(runs.make_at(project, home / link, branch)) == f"{home / link} is, or is reached through, a symbolic link"
#     # A path that reaches the worktrees directory by a link elsewhere is not the plan's worktree as it is written.
#     alias = project.parent / "alias" / "plan-x"
#     assert refused(runs.make_at(project, alias, BRANCH)) == f"{alias} is not a folder directly under {home}"
#
#     # Nothing was made through a link, and nothing was moved.
#     assert (worktrees(project), branches(project)) == before
#     assert not (project.parent / "absent").exists() and not (home / "plan-x").exists()


# def test_make_at_refuses_a_worktrees_directory_that_is_a_link(repos):
#     project = repos.work
#     git(project, "switch", "--quiet", "-c", "notes")
#     # .worktrees is a link to the folder the project is in: by it `.worktrees/work` is the primary checkout,
#     # and a new worktree would be made beside the project.
#     (project / ".worktrees").symlink_to(project.parent)
#     before = (worktrees(project), branches(project))
#
#     for name, branch in (("work", "notes"), ("plan-x", BRANCH)):
#         said = refused(runs.make_at(project, project / ".worktrees" / name, branch))
#         assert f"{project / '.worktrees' / name} is, or is reached through, a symbolic link" in said
#
#     assert (worktrees(project), branches(project)) == before and not (project.parent / "plan-x").exists()


# def test_a_teardown_follows_no_link_where_a_worktree_was(repos):
#     project = repos.work
#     home, outside = linked(repos)
#     (home / "plan-x").symlink_to(outside)
#     listed = worktrees(project)
#
#     # A run record is metadata any local process can write: it names the link, and the branch the worktree is on.
#     gone = runs.teardown(project, runs.Run(str(home / "plan-x"), "csjoshc/outside", "main"), delete_branch=True, own="csjoshc/outside")
#
#     assert (gone.removed, gone.branch_deleted) == (False, False)
#     assert gone.said == f"Nothing was removed: {home / 'plan-x'} is, or is reached through, a symbolic link."
#     # The worktree the link stands for is as it was, and so is the link.
#     assert worktrees(project) == listed and (outside / "page.txt").is_file() and (home / "plan-x").is_symlink()
#     assert "csjoshc/outside" in branches(project)
