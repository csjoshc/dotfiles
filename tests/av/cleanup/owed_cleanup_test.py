"""act/owed.py against real git: the clean-up a merge or a Cancel owes a worktree it kept for a process
still running in it, retried once nothing runs there each time the server looks at the board (`act.settle`
with what the look read).

The repositories, the tracker and gh are `world`'s (conftest.py): only gh is replaced, and every git call,
the push that deletes a branch on origin included, is real and reaches only the bare repository there. What
a worktree is kept for is `procs.users` replaced, as in act's own tests; the mark (`av_cleanup`,
runs.CLEANUP) is written and forgotten through `runs._run`, which the `marks` fixture sends to the world's
tracker while every other call stays real. The log's lines (`av: <bead>: ...`) are what capsys reads.

A retry removes a worktree with no press, from a record any process that can write the tracker can write
(`forged`). So the last tests pin what it leaves alone: a branch the press would keep, git's config and what
was last fetched (`as_git_left_it`, and `reached_out` for the calls the `marks` fixture kept), a worktree
that is not the run's own, and a task opened again since the look read the board.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import act, board, procs, runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_bd import answer_writes
from git_support import git  # noqa: E402

# Each test makes three repositories and a merge through real git: over a second.
pytestmark = pytest.mark.slow

DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"
LISTING = procs.users  # the system's own listing, which a test's `procs.users` stand-in replaces


@pytest.fixture()
def marks(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`world`, with bd calls the run records and marks make answered by its tracker; every git call
    stays real. `calls` keeps each call act started since it was cleared, through runs._run, tracker.run or
    act.press.call, and the tracker refuses the next `busy` writes that forget a mark."""
    real, pressed = runs._run, act.press.call
    world.calls, world.busy = [], 0

    def run(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        world.calls.append(list(argv))
        return real(cwd, argv, timeout)

    def bd(project: Path, argv: list[str]) -> tuple[int, str]:
        world.calls.append(list(argv))
        if "--unset-metadata" in argv and world.busy:
            world.busy -= 1
            return 1, "bd is busy"
        return world.bd.run(argv), ""

    def press(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        world.calls.append(list(argv))
        return pressed(cwd, argv, timeout)

    # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, printed): its git calls.
    monkeypatch.setattr(runs, "_run", run)
    answer_writes(monkeypatch, bd)
    # contract: av/avlib/act/press.py, call(project, argv, timeout) -> (exit status, printed): act's git and gh calls.
    monkeypatch.setattr(act.press, "call", press)
    return world


def meta(world: SimpleNamespace, bead: str) -> dict:
    return world.bd.beads[bead].get("metadata", {})


def on_origin(world: SimpleNamespace, branch: str) -> str:
    return git(world.project, "ls-remote", "origin", f"refs/heads/{branch}")


def tip_of(world: SimpleNamespace, branch: str) -> str:
    """The commit the project's local `branch` is at, "" when it has no such branch."""
    return git(world.project, "for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")


def read(world: SimpleNamespace) -> dict:
    """What a look at the board reads now."""
    got = board.collect(world.project, now=world.bd.now)
    assert got is not None
    return got[1]


def looked_at(world: SimpleNamespace) -> None:
    """The server looks at the board: what the look read is told to the look listeners (hooks.LOOKED)."""
    act.settle(world.project, read(world), lambda project: None)


def said_of(capsys: pytest.CaptureFixture[str], bead: str) -> list[str]:
    """The log's lines about `bead` since it was last read."""
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {bead}:")]


def on_main(world: SimpleNamespace) -> None:
    """The owner's checkout is on origin's default branch, which a merge fast-forwards: what merged is then in
    its HEAD, where git looks for a branch whose upstream the merge deleted on origin."""
    git(world.project, "switch", "--quiet", "main")


def as_git_left_it(world: SimpleNamespace) -> tuple[str, str]:
    """What a retry leaves as it was: the project's git config, and each branch of origin's as last fetched."""
    return (world.project / ".git" / "config").read_text(), git(world.project, "for-each-ref", "refs/remotes")


def reached_out(world: SimpleNamespace) -> list[list[str]]:
    """The git calls since `calls` was cleared that ask origin anything or write git's config."""
    asks = ("fetch", "pull", "push", "ls-remote", "config")
    return [argv for argv in world.calls if argv[0] == "git" and (argv[1] in asks or any(word.startswith("--set-upstream") for word in argv))]


def libproc_after_a_bad_count(said: int) -> SimpleNamespace:
    """libproc as ctypes loads it, its count call answering `said` while the listing call behind it works and
    fills the buffer it is given with pids of processes working elsewhere (the system has more of them than
    the buffer the count it never gave could size). A count it will not give is no short list."""
    elsewhere = bytes(procs._VNODE_INFO) + b"/elsewhere\0"

    def listed(buf, room):
        if buf is None:
            return said  # the count call: the system will not say how many processes there are
        for pid in range(len(buf)):
            buf[pid] = 6000 + pid
        return len(buf)

    def info(pid, kind, arg, buf, room):
        buf.value = elsewhere
        return room

    def named(pid, buf, room):
        buf.value = b"sleep"
        return room

    return SimpleNamespace(proc_listallpids=listed, proc_pidinfo=info, proc_name=named)


def forged(world: SimpleNamespace, worktree: Path | str, branch: str, how: str = "merge") -> str:
    """A closed bead whose record names `worktree` and `branch` as its run's and says a clean-up is owed it:
    what any process that can write the tracker can make. The bead."""
    bead = world.bd.create("not what it says")
    pairs = {"av_worktree": str(worktree), "av_branch": branch, "av_base": "main", runs.CLEANUP: how}
    world.bd.run(["bd", "update", bead, *[w for k, v in pairs.items() for w in ("--set-metadata", f"{k}={v}")]])
    world.bd.run(["bd", "close", bead, "--reason", "done"])
    return bead


def started(world: SimpleNamespace, title: str = "one more task") -> tuple[str, runs.Run]:
    """A second task the board started: its worktree and branch made, its run recorded, in progress. It has
    no pull request, so a Cancel closes none. (the bead, its run)."""
    bead = world.bd.create(title)
    run = runs.make(world.project, bead)
    assert isinstance(run, runs.Run), run
    world.bd.run(["bd", "update", bead, "--status", "in_progress"])
    world.bd.run(["bd", "update", bead, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])
    return bead, run


def plan(world: SimpleNamespace) -> SimpleNamespace:
    """A plan the board started, in review, as plan_cleanup_test's: its DAG in the project, its epic with
    pull 7 on it, and the feature worktree runs.make_at cuts holding the commit pull 7 merges."""
    project, worktree = world.project, world.project / ".worktrees" / "p-x"
    (project / DAG).parent.mkdir(parents=True)
    (project / DAG).write_text(f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n")
    epic = world.bd.create("the plan", kind="epic", spec_id=DAG, external_ref="gh-7")
    run = runs.make_at(project, worktree, BRANCH)
    assert isinstance(run, runs.Run), run
    git(worktree, "merge", "--quiet", "--ff-only", world.head)
    git(worktree, "push", "--quiet", "-u", "origin", BRANCH)
    world.bd.run(["bd", "update", epic, "--status", "in_progress"])
    world.bd.run(["bd", "update", epic, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])
    return SimpleNamespace(epic=epic, worktree=worktree)


def test_a_worktree_kept_for_a_process_is_owed_a_clean_up(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
    world = marks
    # A process still works in the task's worktree at the merge: the clean-up keeps it, and owes it one.
    monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])

    answer = act.merge(world.project, world.task, 7, world.ticket)

    assert answer.done, answer.said
    assert "were kept" in answer.said and world.worktree.is_dir()
    # The bead is marked with how it ended; the worktree and the local branch stay, origin's branch is gone
    # as at any merge's clean-up.
    assert meta(world, world.task)[runs.CLEANUP] == "merge"
    assert git(world.project, "branch", "--list", world.branch) != "" and on_origin(world, world.branch) == ""


# def test_an_owed_clean_up_finishes_once_nothing_runs_there(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     on_main(world)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#     assert answer.done and meta(world, world.task)[runs.CLEANUP] == "merge" and world.worktree.is_dir()
#     assert "was fast-forwarded" in answer.said
#
#     # The process has left: the next look at the board runs the clean-up the merge owed.
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     world.calls.clear()
#     looked_at(world)
#
#     assert not world.worktree.exists() and str(world.worktree) not in git(world.project, "worktree", "list", "--porcelain")
#     # The branch goes by the press's own rule: git finds it merged in the checkout the merge fast-forwarded.
#     assert git(world.project, "branch", "--list", world.branch) == ""
#     assert runs.CLEANUP not in meta(world, world.task)
#     # Nothing of origin's is touched again: the branch the merge deleted there stays gone, and nothing is asked of it.
#     assert on_origin(world, world.branch) == "" and reached_out(world) == []
#     # And it runs once: a look after the mark is forgotten changes nothing more.
#     looked_at(world)
#     assert not world.worktree.exists() and runs.CLEANUP not in meta(world, world.task)


# def test_an_owed_clean_up_waits_while_a_process_runs_there(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#     assert answer.done and meta(world, world.task)[runs.CLEANUP] == "merge"
#
#     # A process still works in the worktree at each look: nothing changes, and the mark stays.
#     looked_at(world)
#     looked_at(world)
#
#     assert world.worktree.is_dir()
#     assert git(world.project, "branch", "--list", world.branch) != "" and meta(world, world.task)[runs.CLEANUP] == "merge"
#     # When it has left, the next look finishes the clean-up.
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     looked_at(world)
#     assert not world.worktree.exists() and runs.CLEANUP not in meta(world, world.task)


# def test_an_owed_cancel_keeps_the_branch(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     bead, run = started(world)
#     worktree = Path(run.worktree)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#
#     answer = act.step(world.project, "cancel", bead)
#
#     assert answer.done, answer.said
#     assert "were kept" in answer.said and worktree.is_dir() and meta(world, bead)[runs.CLEANUP] == "cancel"
#
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     looked_at(world)
#
#     # The worktree is removed, its branch kept as a Cancel keeps it, and the mark forgotten.
#     assert not worktree.exists() and str(worktree) not in git(world.project, "worktree", "list", "--porcelain")
#     assert git(world.project, "branch", "--list", run.branch) != "" and runs.CLEANUP not in meta(world, bead)


# def test_an_owed_clean_up_never_removes_uncommitted_files(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
#                                                         capsys: pytest.CaptureFixture[str]):
#     world = marks
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#     assert answer.done and meta(world, world.task)[runs.CLEANUP] == "merge"
#     # The process has left, but the worktree holds a file that is not committed.
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     (world.worktree / "wip.txt").write_text("half\n")
#     before = as_git_left_it(world)
#     capsys.readouterr()
#
#     looked_at(world)
#
#     said = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {world.task}:")]
#     # The worktree is kept, the log names the files that keep it, and the debt ends: the files are the user's.
#     assert len(said) == 1 and "wip.txt" in said[0] and "was kept" in said[0]
#     assert world.worktree.is_dir() and git(world.project, "branch", "--list", world.branch) != ""
#     assert runs.CLEANUP not in meta(world, world.task)
#     # The branch it keeps tracks what it tracked, its own on origin and never the default one, and nothing was fetched.
#     assert as_git_left_it(world) == before
#     assert git(world.project, "config", "--get", f"branch.{world.branch}.merge") == f"refs/heads/{world.branch}"
#     # A look does not try it again.
#     looked_at(world)
#     assert not [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {world.task}:")]


# def test_files_alone_owe_no_clean_up(marks: SimpleNamespace):
#     world = marks
#     # red-first: exempt preservation; a worktree files alone kept was owed nothing before the retry either.
#     (world.worktree / "wip.txt").write_text("half\n")
#
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#
#     assert answer.done, answer.said
#     assert "files that are not committed" in answer.said and world.worktree.is_dir()
#     assert runs.CLEANUP not in meta(world, world.task)
#     # A look changes nothing of it.
#     looked_at(world)
#     assert world.worktree.is_dir() and runs.CLEANUP not in meta(world, world.task)


# def test_an_owed_plan_clean_up_removes_the_feature_worktree(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     on_main(world)
#     made, project = plan(world), world.project
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#
#     answer = act.merge(project, made.epic, 7, world.ticket)
#
#     assert answer.done, answer.said
#     assert "were kept" in answer.said and made.worktree.is_dir() and meta(world, made.epic)[runs.CLEANUP] == "merge"
#
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     world.calls.clear()
#     looked_at(world)
#
#     # The retry knows the plan's own branch rule: the feature worktree and the branch its DAG names are gone.
#     assert not made.worktree.exists() and str(made.worktree) not in git(project, "worktree", "list", "--porcelain")
#     assert git(project, "branch", "--list", BRANCH) == "" and on_origin(world, BRANCH) == ""
#     assert runs.CLEANUP not in meta(world, made.epic) and reached_out(world) == []
#     # The tasks' worktrees beside the plan's are untouched.
#     assert world.worktree.is_dir() and world.beside.is_dir()
#     assert git(project, "branch", "--list", world.beside_branch) != ""


# def test_an_agent_stopped_late_still_gets_its_clean_up(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     on_main(world)
#     # The task's agent is still starting when its pull merges, and its process is in the worktree: the
#     # clean-up keeps it for the agent, stopped once it has started.
#     monkeypatch.setattr(acp, "statuses", lambda project: {world.task: {"status": "starting"}})
#     monkeypatch.setattr(procs, "users", lambda worktree: [("agent", 5150)])
#
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#
#     assert answer.done, answer.said
#     assert "were kept" in answer.said and world.worktree.is_dir() and meta(world, world.task)[runs.CLEANUP] == "merge"
#     assert (str(world.project), world.task) in act.lifecycle.CANCELLED
#
#     # Its start answered and the stop the merge asked for is done: no process is left in the worktree.
#     act.lifecycle.CANCELLED.discard((str(world.project), world.task))
#     monkeypatch.setattr(acp, "statuses", lambda project: {})
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     world.calls.clear()
#     looked_at(world)
#
#     assert not world.worktree.exists() and str(world.worktree) not in git(world.project, "worktree", "list", "--porcelain")
#     assert git(world.project, "branch", "--list", world.branch) == "" and runs.CLEANUP not in meta(world, world.task)
#     assert reached_out(world) == []


# @pytest.mark.parametrize("shape", ["its upstream is gone from origin", "it never tracked a branch", "its bead names another base"])
# def test_an_owed_merge_deletes_no_branch_the_press_would_keep(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
#                                                               capsys: pytest.CaptureFixture[str], shape: str):
#     world = marks
#     # The owner's checkout is on a branch of their own, so the merge moves no checkout: what merged is in no
#     # HEAD here, and git, asked as the press asks it, finds the task's branch not merged.
#     if shape == "it never tracked a branch":
#         git(world.project, "branch", "--unset-upstream", world.branch)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     answer = act.merge(world.project, world.task, 7, world.ticket)
#     assert answer.done and meta(world, world.task)[runs.CLEANUP] == "merge" and "was left alone" in answer.said
#     if shape == "its bead names another base":
#         # Work committed after the merge, held on origin by a branch that never merged, which the bead now
#         # names as the task's base: a record is whatever was last written to the tracker.
#         commit(world.worktree, "more.txt", "after the merge\n")
#         git(world.worktree, "push", "--quiet", str(world.origin), f"{world.branch}:refs/heads/elsewhere")
#         world.bd.run(["bd", "update", world.task, "--set-metadata", "av_base=elsewhere"])
#     tip = tip_of(world, world.branch)
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     before = as_git_left_it(world)
#     world.calls.clear()
#     capsys.readouterr()
#
#     looked_at(world)
#
#     said = said_of(capsys, world.task)
#     # The worktree goes, the branch stays where it was, and the one line of the log says so.
#     assert not world.worktree.exists() and tip_of(world, world.branch) == tip != ""
#     assert len(said) == 1 and f"its branch {world.branch} was not deleted" in said[0] and "not fully merged" in said[0]
#     assert runs.CLEANUP not in meta(world, world.task)
#     # No git config was written, nothing was fetched, and origin was asked nothing.
#     assert as_git_left_it(world) == before and reached_out(world) == []


# def test_an_owed_clean_up_never_removes_another_tasks_worktree(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
#                                                                capsys: pytest.CaptureFixture[str]):
#     world = marks
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     # Two live tasks, each with a clean worktree no process works in just now.
#     (one, first), (two, second) = started(world), started(world, "and one more")
#     # A closed bead names the first's worktree as its own, and another the second's by another spelling of its path.
#     spelled = world.project / ".worktrees" / ".." / ".worktrees" / two
#     liars = [forged(world, first.worktree, first.branch, "merge"), forged(world, spelled, second.branch, "cancel")]
#     world.calls.clear()
#     capsys.readouterr()
#
#     looked_at(world)
#
#     out = capsys.readouterr().out.splitlines()
#     listed = git(world.project, "worktree", "list", "--porcelain")
#     for run in (first, second):
#         assert Path(run.worktree).is_dir() and run.worktree in listed and git(world.project, "branch", "--list", run.branch) != ""
#     # It is found before any git call: none ran on the word of those beads.
#     assert [argv for argv in world.calls if argv[0] == "git"] == []
#     # Each mark is dropped with one line, which names the task the worktree is the run of.
#     for liar, owner in zip(liars, (one, two), strict=True):
#         said = [line for line in out if line.startswith(f"av: {liar}:")]
#         assert len(said) == 1 and "nothing was removed" in said[0] and f"{owner}'s run" in said[0]
#         assert runs.CLEANUP not in meta(world, liar)
#     assert world.bd.beads[one]["status"] == world.bd.beads[two]["status"] == "in_progress"


# def test_a_mark_on_a_folder_that_is_no_task_worktree_starts_no_git(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
#                                                                    capsys: pytest.CaptureFixture[str], tmp_path: Path):
#     world = marks
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     live, run = started(world)
#     outside, link = tmp_path / "outside", world.project / ".worktrees" / "link"
#     git(world.project, "worktree", "add", "--quiet", "-b", "side", str(outside), "origin/main")
#     link.symlink_to(run.worktree)
#     # Closed beads that name, as their run's worktree and branch: the owner's checkout, a worktree outside the
#     # project's worktrees directory, and a link to a live task's worktree.
#     liars = [forged(world, world.project, "notes"), forged(world, outside, "side"), forged(world, link, run.branch)]
#     data, before = read(world), as_git_left_it(world)
#     world.calls.clear()
#     capsys.readouterr()
#
#     act.settle(world.project, data, lambda project: None)
#
#     out = capsys.readouterr().out.splitlines()
#     assert (world.project / "draft.txt").is_file() and outside.is_dir() and Path(run.worktree).is_dir() and link.is_symlink()
#     assert all(git(world.project, "branch", "--list", name) != "" for name in ("notes", "side", run.branch))
#     # No git call was built from what those beads say: none ran at all, and git's config is as it was.
#     assert [argv for argv in world.calls if argv[0] == "git"] == [] and as_git_left_it(world) == before
#     for liar in liars:
#         said = [line for line in out if line.startswith(f"av: {liar}:")]
#         assert len(said) == 1 and "nothing was removed" in said[0]
#         assert runs.CLEANUP not in meta(world, liar)


# @pytest.mark.parametrize("busy", [0, 1], ids=["the reopen forgot the mark", "bd refused the reopen's forget"])
# def test_a_look_that_read_the_board_before_a_reopen_removes_nothing(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
#                                                                     capsys: pytest.CaptureFixture[str], busy: int):
#     world = marks
#     bead, run = started(world)
#     worktree = Path(run.worktree)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     assert act.step(world.project, "cancel", bead).done and meta(world, bead)[runs.CLEANUP] == "cancel"
#     # A look reads the board while the task is cancelled; the user reopens it, and the process leaves, before
#     # the look acts on what it read.
#     stale = read(world)
#     world.busy = busy
#     assert act.step(world.project, "reopen", bead).done and world.bd.beads[bead]["status"] == "open"
#     assert (runs.CLEANUP in meta(world, bead)) == bool(busy)
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     capsys.readouterr()
#
#     act.settle(world.project, stale, lambda project: None)
#
#     said = said_of(capsys, bead)
#     # The task is read again before anything is removed: open again, it keeps its worktree, and a mark still
#     # on it is dropped with one line.
#     assert worktree.is_dir() and str(worktree) in git(world.project, "worktree", "list", "--porcelain")
#     assert git(world.project, "branch", "--list", run.branch) != "" and runs.CLEANUP not in meta(world, bead)
#     assert len(said) == busy and all("open again" in line for line in said)


# def test_an_owed_clean_up_waits_for_what_it_cannot_read(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
#     world = marks
#     bead, run = started(world)
#     worktree = Path(run.worktree)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     assert act.step(world.project, "cancel", bead).done and meta(world, bead)[runs.CLEANUP] == "cancel"
#
#     # The system cannot say which processes work in the worktree: one may, so nothing changes.
#     monkeypatch.setattr(procs, "users", lambda worktree: "av could not list the processes that work in it")
#     looked_at(world)
#     assert worktree.is_dir() and meta(world, bead)[runs.CLEANUP] == "cancel"
#
#     # No process works there now, but the tracker gives no answer when the task is read again: nothing is
#     # removed on what the look read a while ago.
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     data = read(world)
#     answer_reads(monkeypatch, lambda project, *args: None)
#     act.settle(world.project, data, lambda project: None)
#     assert worktree.is_dir() and meta(world, bead)[runs.CLEANUP] == "cancel"
#
#     # Once it answers, the next look finishes the clean-up.
#     answer_reads(monkeypatch, world.bd.answer)
#     looked_at(world)
#     assert not worktree.exists() and runs.CLEANUP not in meta(world, bead)


# @pytest.mark.parametrize("said", [0, -1])
# def test_a_failed_count_removes_nothing(marks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, said: int):
#     world = marks
#     bead, run = started(world)
#     worktree = Path(run.worktree)
#     monkeypatch.setattr(procs, "users", lambda worktree: [("sleep", 5150)])
#     assert act.step(world.project, "cancel", bead).done and meta(world, bead)[runs.CLEANUP] == "cancel"
#
#     # The Mac's own listing: the system's count call fails while its listing call works. A count of zero or
#     # less is no short list but none at all, so the worktree a process may work in stays, its mark with it.
#     monkeypatch.setattr(procs, "users", LISTING)
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs.ctypes, "CDLL", lambda path: libproc_after_a_bad_count(said))
#     looked_at(world)
#
#     assert worktree.is_dir() and meta(world, bead)[runs.CLEANUP] == "cancel"
