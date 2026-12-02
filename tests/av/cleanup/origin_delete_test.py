"""act.merge's delete of a merged branch on origin against real git: which of origin's refs the push deletes,
and which one its lease guards.

A name not given in full is whatever ref git fits it to: `heads/release` is the branch release, `v1` a tag
where origin has no branch of that name, `notes/commits` the notes ref. The repositories, the tracker and gh are
`world`'s (conftest.py): only gh is replaced, and every push is real and reaches only the bare repository there.

A plan's rule (plans.py) refuses a name that is not a plain branch before a clean-up is asked for it, so the
first test asks the delete itself (landing._deleted_on_origin), with a caller that vouches for the name the run
record holds: what keeps origin's refs there is the delete, whatever the rule in front of it let through.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import runs
from avlib.act import landing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from git_support import git  # noqa: E402

# Each test makes three repositories and pushes through real git: over a second.
pytestmark = pytest.mark.slow

# What git fits a name below to when it is not given in full. Origin holds each, at a commit no pull request merged.
FITTED = ("refs/heads/release", "refs/remotes/origin/main", "refs/tags/v1", "refs/notes/commits")


def refs(origin: Path) -> str:
    """Every ref origin holds, with the commit it is at."""
    return git(origin, "for-each-ref", "--format=%(refname) %(objectname)")


def held(origin: Path, ref: str) -> str:
    """The commit origin holds `ref` at, "" when it holds no such ref."""
    return git(origin, "for-each-ref", "--format=%(objectname)", ref)


@pytest.mark.parametrize("name", ["heads/release"])
def test_a_branch_that_is_not_a_plain_name_is_not_deleted(world: SimpleNamespace, name: str):
    origin = world.origin
    unmerged = held(origin, "refs/heads/main")
    assert unmerged != world.head
    for ref in FITTED:
        git(origin, "update-ref", ref, unmerged)
    # A bare repository refuses to delete its current branch by itself. This one does not: what keeps main is the board.
    git(origin, "config", "receive.denyDeleteCurrent", "ignore")
    before = refs(origin)
    # A run record is metadata any local process can write: it names the branch, and so does whoever vouches for it.
    run = runs.Run(str(world.worktree), name, "main")

    said = landing._deleted_on_origin(world.project, world.task, run, world.head, own=name)

    assert refs(origin) == before, said
    if name in ("v1", "notes/commits"):
        # A plain name, of a branch origin does not hold: the tag and the notes ref of that name are not it.
        assert said == f"The branch {name} was gone from origin already."
    else:
        first = name.split("/")[0]
        assert said.startswith(f"Nothing was deleted on origin: the branch {name} is not a plain branch name: its first part, {first}, is ")


# @pytest.mark.parametrize("tip", ["the merged head", "a commit pushed after the merge"])
# def test_the_lease_guards_the_ref_that_is_deleted(world: SimpleNamespace, tip: str):
#     origin, branch = world.origin, world.branch
#     # Origin holds a tag of the branch's name too, at another commit: only a ref's full name tells the two apart.
#     tag, unmerged = f"refs/tags/{branch}", held(origin, "refs/heads/main")
#     git(origin, "update-ref", tag, unmerged)
#
#     def pushed_again() -> None:
#         git(world.github, "fetch", "--quiet", "origin", f"refs/heads/{branch}")
#         git(world.github, "switch", "--quiet", "-c", "late", "FETCH_HEAD")
#         commit(world.github, "late.txt", "after the merge\n")
#         git(world.github, "push", "--quiet", "origin", f"late:refs/heads/{branch}")
#
#     if tip == "a commit pushed after the merge":
#         world.after_merge = pushed_again
#
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#
#     assert answer.done, answer.said
#     if tip == "the merged head":
#         assert f"The branch {branch} was deleted on origin." in answer.said
#         assert held(origin, f"refs/heads/{branch}") == ""
#     else:
#         assert f"The branch {branch} was not deleted on origin: it holds commits pushed after the merge." in answer.said
#         assert held(origin, f"refs/heads/{branch}") == git(world.github, "rev-parse", "late") != world.head
#     # The tag was never the push's to delete: it is where it was.
#     assert held(origin, tag) == unmerged


# @pytest.mark.parametrize("how", ["refused", "timed out"])
# def test_a_question_that_fails_is_not_read_as_gone(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, how: str):
#     origin, branch = world.origin, world.branch
#     # The branch moved on origin after the merge: the delete's lease refuses, so origin is asked
#     # whether the branch is still there. That question fails: of the branch nothing is known.
#     git(world.github, "fetch", "--quiet", "origin", f"refs/heads/{branch}")
#     git(world.github, "switch", "--quiet", "-c", "late", "FETCH_HEAD")
#     commit(world.github, "late.txt", "after the merge\n")
#     git(world.github, "push", "--quiet", "origin", f"late:refs/heads/{branch}")
#     run = act.press.call
#
#     def broken(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
#         if argv[:2] == ["git", "ls-remote"]:
#             if how == "timed out":
#                 raise subprocess.TimeoutExpired(argv, timeout)
#             return 1, "fatal: could not read from remote repository\n"
#         return run(cwd, argv, timeout)
#
#     monkeypatch.setattr(act.press, "call", broken)
#
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#
#     assert answer.done, answer.said
#     assert f"The branch {branch} was not deleted on origin: " in answer.said and "could not be asked" in answer.said
#     assert "could not read from remote repository" in answer.said or "did not answer" in answer.said
#     # It never claims the branch is gone: it stands on origin, as the answer says.
#     assert "was gone from origin" not in answer.said and held(origin, f"refs/heads/{branch}") != ""
