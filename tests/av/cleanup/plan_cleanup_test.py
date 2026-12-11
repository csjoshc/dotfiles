"""landing.merge's clean-up of a /todo plan against real git: what a done merge leaves of the plan's feature
worktree and of its branch, here and on origin; what a Cancel's teardown leaves of a worktree a link
stands for; and what a Start and a clean-up leave of main when the plan's branch is main in another case.

The repositories, the tracker and gh are `world`'s (conftest.py): only gh is replaced, and every git call, the
push that deletes a branch on origin included, is real and reaches only the bare repository there. The plan is
made on top of it: a DAG in the project, its epic with pull 7 on it as `todo.py link` puts it, and the feature
worktree runs.make_at cuts, onto which the drive landed the commit pull 7 holds, as `todo.py land` lands one.
The agent a Start starts is in memory (`host`).
"""

import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import runs
from avlib.acp import harnesses, supervisor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from act_support import Host  # noqa: E402
from avlib.act import landing
from avlib.act.landing import step
from fake_bd import answer_writes
from git_support import git  # noqa: E402

# Each test makes three repositories and a merge through real git: over a second.
pytestmark = pytest.mark.slow

DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"


def plan(world: SimpleNamespace) -> SimpleNamespace:
    """A plan the board started, in review: (its epic, its feature worktree)."""
    project, worktree = world.project, world.project / ".worktrees" / "p-x"
    (project / DAG).parent.mkdir(parents=True)
    (project / DAG).write_text(f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n")
    epic = world.bd.create("the plan", kind="epic", spec_id=DAG, external_ref="gh-7")
    run = runs.make_at(project, worktree, BRANCH)
    assert isinstance(run, runs.Run), run
    # The drive landed its ticket's commit on the feature branch and pushed it: pull 7 is at that commit.
    git(worktree, "merge", "--quiet", "--ff-only", world.head)
    git(worktree, "push", "--quiet", "-u", "origin", BRANCH)
    world.bd.run(["bd", "update", epic, "--status", "in_progress"])
    world.bd.run(["bd", "update", epic, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])
    return SimpleNamespace(epic=epic, worktree=worktree)


@pytest.fixture()
def host(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> Host:
    """The agents a Start starts, in memory (act_support.Host) over `world`: acp is Host's and a run is
    recorded in `world`'s tracker, while every git call stays real."""
    made = Host(world.bd, world.project)
    for name in ("start", "stop", "resume", "send", "release", "holds", "statuses", "offers"):
        monkeypatch.setattr(supervisor, name, getattr(made, name))
    monkeypatch.setattr(harnesses, "HARNESSES", made.rows)
    answer_writes(monkeypatch, lambda project, argv: (world.bd.run(argv), ""))
    return made


def on_origin(world: SimpleNamespace, branch: str) -> str:
    return git(world.project, "ls-remote", "origin", f"refs/heads/{branch}")


def refs(project: Path) -> str:
    """Every ref the project holds, with the commit it is at."""
    return git(project, "for-each-ref", "--format=%(refname) %(objectname)")


def primary(world: SimpleNamespace) -> dict:
    """What the clean-up could change of the primary checkout and of main: where the checkout is, what git says
    of its files, and the commit main is at here."""
    project = world.project
    return {
        "branch": git(project, "symbolic-ref", "--short", "HEAD"),
        "commit": git(project, "rev-parse", "HEAD"),
        "status": git(project, "status", "--porcelain", "--untracked-files=all"),
        "main": git(project, "rev-parse", "refs/heads/main"),
    }


def test_a_merged_plan_leaves_nothing_behind(world: SimpleNamespace):
    made, project = plan(world), world.project
    before = primary(world)

    answer = landing.merge(project, made.epic, 7, world.ticket)

    assert answer.done, answer.said
    assert f"The worktree at {made.worktree} was removed and its branch {BRANCH} deleted." in answer.said
    assert f"The branch {BRANCH} was deleted on origin." in answer.said
    # The feature worktree, the local feature branch and origin's feature branch are gone.
    assert not made.worktree.exists() and str(made.worktree) not in git(project, "worktree", "list", "--porcelain")
    assert git(project, "branch", "--list", BRANCH) == "" and on_origin(world, BRANCH) == ""
    # Main is untouched: it is here where it was, origin still has it, and what merged is on it.
    assert primary(world) == before and on_origin(world, "main") != ""
    assert git(world.origin, "merge-base", "--is-ancestor", world.head, "main") == ""
    # The worktrees of the tasks beside the plan are as they were.
    assert world.worktree.is_dir() and world.beside.is_dir()
    assert git(project, "branch", "--list", world.beside_branch) != ""


@pytest.mark.parametrize("names_main", ["the run", "the run and the DAG"])
def test_a_plan_whose_run_names_main_keeps_main_here_and_on_origin(world: SimpleNamespace, names_main: str):
    made, project = plan(world), world.project
    # A run record is metadata any local process can write, and a DAG a file: one names main, or both do.
    world.bd.run(["bd", "update", made.epic, "--set-metadata", "av_branch=main"])
    if names_main == "the run and the DAG":
        (project / DAG).write_text(f"Feature-Worktree: {made.worktree}\nFeature-Branch: main\n")
    before = primary(world)

    answer = landing.merge(project, made.epic, 7, world.ticket)

    assert answer.done, answer.said
    assert "Nothing was deleted on origin: 'main' is not the task's branch" in answer.said
    assert primary(world) == before and on_origin(world, "main") != ""
    # The plan's own branch is not the one the run named: it stays too, here and on origin.
    assert git(project, "branch", "--list", BRANCH) != "" and on_origin(world, BRANCH) != ""



def test_a_plan_on_main_in_another_case_keeps_main(world: SimpleNamespace):
    made, project = plan(world), world.project
    # The DAG and the run both name `Main`. A file system that ignores letter case holds that as main, and git
    # there deletes main by that name.
    (project / DAG).write_text(f"Feature-Worktree: {made.worktree}\nFeature-Branch: Main\n")
    world.bd.run(["bd", "update", made.epic, "--set-metadata", "av_branch=Main"])
    before = primary(world)

    answer = landing.merge(project, made.epic, 7, world.ticket)

    assert answer.done, answer.said
    # The DAG vouches for no branch, so none is deleted: main is here where it was, and origin still has it.
    assert git(project, "branch", "--list", "main") != "", answer.said
    assert primary(world) == before and on_origin(world, "main") != ""
    assert "its branch Main was kept" in answer.said and "Nothing was deleted on origin: 'Main' is not the task's branch" in answer.said
    # The branch the plan's drive worked on is not the one named: it stays too, here and on origin.
    assert git(project, "branch", "--list", BRANCH) != "" and on_origin(world, BRANCH) != ""



def test_a_plan_on_main_in_another_case_is_not_started(world: SimpleNamespace, host: Host):
    project, worktree = world.project, world.project / ".worktrees" / "p-x"
    (project / DAG).parent.mkdir(parents=True)
    (project / DAG).write_text(f"Feature-Worktree: {worktree}\nFeature-Branch: Main\n")
    epic = world.bd.create("the plan", kind="epic", spec_id=DAG)
    # A file system that ignores letter case holds a branch `Main` as main. After a gc main is in packed-refs
    # alone, so no file of that name stands in git's way: it makes the branch, and reads main from it.
    git(project, "pack-refs", "--all")
    before = (copy.deepcopy(world.bd.beads), refs(project), git(project, "worktree", "list", "--porcelain"))

    answer = step(project, "start", epic)

    said = "Nothing started: the Feature-Branch its DAG names, Main, is origin's default branch, main, in another case."
    assert (answer.done, answer.said) == (False, said)
    # No agent, no worktree, no branch, and nothing set on the epic: main is the one branch of its name, where it was.
    assert host.agents == {} and not worktree.exists()
    assert (world.bd.beads, refs(project), git(project, "worktree", "list", "--porcelain")) == before



def test_a_cancel_follows_no_link_where_the_plans_worktree_was(world: SimpleNamespace):
    made, project = plan(world), world.project
    # A worktree of the project's outside its worktrees directory, and a link to it where a plan's would be. The
    # epic's run names the link, as a run record any local process wrote can.
    outside, link = project.parent / "outside", project / ".worktrees" / "link"
    git(project, "worktree", "add", "--quiet", "-b", "csjoshc/outside", str(outside))
    link.symlink_to(outside)
    world.bd.run(["bd", "update", made.epic, "--set-metadata", f"av_worktree={link}", "--set-metadata", "av_branch=csjoshc/outside"])
    del world.bd.beads[made.epic]["external_ref"]  # no pull request is open on it: the Cancel has none to close
    listed = git(project, "worktree", "list", "--porcelain")

    answer = step(project, "cancel", made.epic)

    # The plan is cancelled, and its teardown removed nothing by way of the link: the worktree it stands for is there.
    assert answer.done, answer.said
    assert f"Nothing was removed: {link} is, or is reached through, a symbolic link." in answer.said
    assert git(project, "worktree", "list", "--porcelain") == listed and (outside / "page.txt").is_file() and link.is_symlink()
    assert made.worktree.is_dir() and git(project, "branch", "--list", "csjoshc/outside") != ""

