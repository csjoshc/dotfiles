"""act.merge against real git, and the task it leaves behind: once one task's pull request merged, the branch
of another task cut from the same main no longer contains origin's main, and the merge's answer counts it.

The repositories, the tracker and gh are `world`'s (conftest.py): only gh is replaced, and every git call is
real. The other task is given its run record here, as a Start from the board leaves one; no agent runs it.
"""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import act, runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from git_support import git  # noqa: E402

# The test makes three repositories and a merge through real git: over a second.
pytestmark = pytest.mark.slow


def contains_main(world: SimpleNamespace) -> bool:
    """Whether the other task's branch contains what origin's main holds now."""
    git(world.project, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main")
    asked = ["git", "merge-base", "--is-ancestor", "origin/main", world.beside_branch]
    return subprocess.run(asked, cwd=world.project, check=False, capture_output=True).returncode == 0


def test_a_merge_counts_the_tasks_it_left_behind(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
    other = world.beside.name
    record = {"av_worktree": str(world.beside), "av_branch": world.beside_branch, "av_base": "main"}
    world.bd.run(["bd", "update", other, "--status", "in_progress"])
    world.bd.run(["bd", "update", other, *[word for key, value in record.items() for word in ("--set-metadata", f"{key}={value}")]])
    # The mark is written through runs, whose bd calls go to the fake tracker; its git calls stay real.
    real = runs._run
    monkeypatch.setattr(runs, "_run", lambda cwd, argv, timeout: (world.bd.run(argv), "") if argv[0] == "bd" else real(cwd, argv, timeout))
    assert contains_main(world)

    answer = act.merge(world.project, world.task, 7, world.ticket)

    assert answer.done, answer.said
    # Main moved on origin, and the other task's branch was cut before it did.
    assert not contains_main(world)
    assert answer.said.endswith(" Told 0 running tasks to update their branch; 1 stopped task shows Behind main.")
    assert runs.marks(world.bd.beads[other]) == {runs.BEHIND: "7"}
    # Its worktree and what its agent left there are as they were: the merge moved nothing of the other task's.
    assert (world.beside / "wip.txt").read_text() == "half\n" and git(world.beside, "symbolic-ref", "--short", "HEAD") == world.beside_branch
