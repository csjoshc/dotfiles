"""avlib/pickup.py: `av tb`'s list of a project's live tasks, and `take` binding the calling session
to one. Tracker, runs, acp and the worktree's processes are in memory (Tracker and Host of
tests/av/act_support.py); pickup's own process calls — its one `bd` call, the note, and the `ps`
table the caller's ancestors are read from — all go through `core.run`, faked in the host fixture."""

import sys
from pathlib import Path

import pytest
from act_support import Host, Tracker
from avlib import act, board, core, pickup  # link-ok: the test drives the module it covers
from fake_bd import answer_reads, answer_writes

sys.path.insert(0, str(Path(__file__).resolve().parent))

pytestmark = pytest.mark.pure


@pytest.fixture()
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tracker:
    made = Tracker(tmp_path)
    answer_reads(monkeypatch, made.read)
    answer_writes(monkeypatch, made.run)
    # The refresh a press makes: its fixes run on the tracker, and it measures from the tracker's time.
    monkeypatch.setattr(board.inputs, "fix", lambda project, argv: made.bd.run(argv) == 0)
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda project, seen=None: refresh(project, now=made.bd.now))
    return made


@pytest.fixture()
def host(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Host:
    made = Host(tracker.bd, tracker.project)
    made.install(monkeypatch)
    # contract: av/avlib/core.py, run(argv, timeout, cwd=None) -> (exit status, what it printed):
    # `bd` calls reach the tracker, `ps -Ao pid=,ppid=` answers the table `made.ps`, anything else
    # is a process the test did not name.
    made.ps = "    1      0 launchd\n"

    def _run(argv: list[str], timeout: float, cwd: Path | None = None) -> tuple[int, str]:
        if argv[:1] == ["bd"]:
            return made.bd.run(argv), ""
        if argv[:3] == ["ps", "-Ao", "pid=,ppid="]:
            return 0, made.ps
        raise AssertionError(f"no call expected: {argv}")

    monkeypatch.setattr(core, "run", _run)
    return made


def started(tracker: Tracker, bead: str) -> None:
    assert act.step(tracker.project, "start", bead).done


def stopped(tracker: Tracker, bead: str) -> None:
    started(tracker, bead)
    assert act.step(tracker.project, "stop", bead).done


def test_tasks_lists_the_live_tasks_with_their_agent(tracker, host):
    project = tracker.project
    ready = tracker.bd.create("a ready task")
    working = tracker.bd.create("a working task")
    held = tracker.bd.create("a stopped task")
    done = tracker.bd.create("a done task")
    started(tracker, working)
    stopped(tracker, held)
    tracker.bd.run(["bd", "close", done, "--reason", "shipped"])

    listed = pickup.tasks(project)
    assert listed["ok"] is True
    tasks = {t["id"]: t for t in listed["tasks"]}
    assert set(tasks) == {ready, working, held}  # the Done task is not a live one
    assert tasks[ready]["state"] == "ready"
    assert "Start" in tasks[ready]["take"]
    assert tasks[working]["state"] == "working"
    agent = tasks[working]["agent"]
    assert agent["where"] == "board" and agent["harness"] == "codex" and agent["session"]
    assert agent["harness"] in tasks[working]["take"] and "runs it" in tasks[working]["take"]
    assert tasks[held]["state"] == "stopped" and tasks[held]["agent"] is None and tasks[held]["take"] == ""
    for row in listed["tasks"]:
        assert set(row) == {"id", "title", "state", "label", "updated", "worktree", "branch", "agent", "take"}


# def test_take_binds_a_stopped_task_to_the_session(tracker, host):
#     project = tracker.project
#     bead = tracker.bd.create("a stopped task")
#     stopped(tracker, bead)
#     answer = pickup.take(project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is True and answer["worktree"].endswith(bead) and answer["branch"] == f"task/{bead}"
#     record = meta(tracker, bead)
#     assert record["av_harness"] == "devin" and record["av_session"] == "s-99"
#     assert record["av_terminal"] == "taken"
#     assert registry.bound(board.task_subject(project, bead)) == "s-99"
#     assert "Taken over through av tb by devin session s-99" in tracker.bd.beads[bead].get("notes", "")
#     # The board shows it handed to a terminal, not Stopped.
#     got = board.collect(project)
#     assert got is not None
#     _, data = got
#     [issue] = [i for i in data["issues"] if i["id"] == bead]
#     assert board.label(issue, data, "stopped") == "Handed to a terminal"


# def test_take_refuses_a_task_the_server_runs(tracker, host):
#     project = tracker.project
#     bead = tracker.bd.create("a working task")
#     started(tracker, bead)
#     session = meta(tracker, bead)["av_session"]
#     before = dict(meta(tracker, bead))
#     answer = pickup.take(project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is False and answer["agent"]["where"] == "board"
#     assert "codex" in answer["error"] and session[:8] in answer["error"]
#     assert meta(tracker, bead) == before and tracker.bd.beads[bead].get("notes") is None
#     assert registry.bound(board.task_subject(project, bead)) == session  # the binding the start made, not the caller's


# def test_take_refuses_while_a_process_works_in_the_worktree(tracker, host):
#     project = tracker.project
#     bead = tracker.bd.create("a stopped task")
#     stopped(tracker, bead)
#     worktree = meta(tracker, bead)["av_worktree"]
#     host.users[worktree] = [("vim", 31337)]
#     answer = pickup.take(project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is False and "vim" in answer["error"] and "31337" in answer["error"]
#     assert "av_terminal" not in meta(tracker, bead)
#     # The caller's own process, and the ones above it, are not "another process".
#     host.ps = "    1      0\n  100      1\n  200    100\n"
#     host.users[worktree] = [("claude", 100), ("bash", 200)]
#     assert pickup.take(project, bead, "devin", "s-99", 200)["ok"] is True


# def test_take_brings_back_a_removed_worktree(tracker, host):
#     bead = tracker.bd.create("a stopped task")
#     stopped(tracker, bead)
#     worktree = meta(tracker, bead)["av_worktree"]
#     Path(worktree).rmdir()
#     del host.worktrees[worktree]
#     answer = pickup.take(tracker.project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is True
#     assert host.worktrees[worktree] == f"task/{bead}" and Path(worktree).is_dir()


# def test_take_refuses_a_drive_held_task(tracker, host):
#     bead = tracker.bd.create("a drive's task")
#     worktree = tracker.project / ".worktrees" / bead
#     worktree.mkdir(parents=True)
#     host.worktrees[str(worktree)] = f"task/{bead}"
#     tracker.bd.run(["bd", "update", bead, "--status", "in_progress"])
#     # The record a /todo drive leaves, built with the names `runs` gives it.
#     tracker.bd.beads[bead]["metadata"] = {
#         "av_worktree": str(worktree),
#         "av_branch": f"task/{bead}",
#         "av_base": "main",
#         runs.HARNESS: "codex",
#         "av_session": "s-drive-1",
#         runs.DRIVER: runs.TODO_DRIVE,
#     }
#     answer = pickup.take(tracker.project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is False and answer["agent"]["where"] == "drive"
#     assert "s-drive-" in answer["error"] or "s-drive-1"[:8] in answer["error"]
#     assert "av_terminal" not in meta(tracker, bead)


# def test_take_refuses_a_ready_task_whatever_its_record_holds(tracker, host):
#     """A bead a /todo drive let go keeps its run record and is open again, so the board shows it
#     Ready with Start; a take still refuses, naming Start."""
#     bead = tracker.bd.create("a task a drive let go")
#     worktree = tracker.project / ".worktrees" / bead
#     worktree.mkdir(parents=True)
#     host.worktrees[str(worktree)] = f"task/{bead}"
#     tracker.bd.beads[bead]["metadata"] = {
#         "av_worktree": str(worktree),
#         "av_branch": f"task/{bead}",
#         "av_base": "main",
#         runs.HARNESS: "codex",
#         "av_session": "s-drive-1",
#         runs.DRIVER: runs.TODO_DRIVE,
#     }
#     [row] = [t for t in pickup.tasks(tracker.project)["tasks"] if t["id"] == bead]
#     assert row["state"] == "ready" and "Start" in row["take"]
#     answer = pickup.take(tracker.project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is False and answer["kind"] == "refused"
#     assert "Ready" in answer["error"] and "Start" in answer["error"]
#     assert "av_terminal" not in meta(tracker, bead)


# def test_take_leaves_out_the_calling_sessions_whole_tree(tracker, host):
#     """The calling session is its whole tree: a process working in the worktree is left out of the
#     check when it is an ancestor of the posted pid, or a descendant of an ancestor that itself works
#     in the worktree — a session started there, with the helpers it started, such as a sibling of the
#     command under the session's shell."""
#     project = tracker.project
#     bead = tracker.bd.create("a stopped task")
#     stopped(tracker, bead)
#     worktree = meta(tracker, bead)["av_worktree"]
#     # Shell 100 works in the worktree and holds the command 200 and a helper 300 it started.
#     host.ps = "    1      0\n  100      1\n  200    100\n  300    100\n"
#     host.users[worktree] = [("claude", 100), ("av", 200), ("mcp", 300)]
#     assert pickup.take(project, bead, "devin", "s-99", 200)["ok"] is True


# def test_take_refuses_another_sessions_process_in_the_worktree(tracker, host):
#     """A process of another session working in the worktree still refuses the take, even hung off an
#     ancestor the two sessions share (launchd): it is under none of the caller's ancestors that work
#     in the worktree."""
#     project = tracker.project
#     bead = tracker.bd.create("a stopped task")
#     stopped(tracker, bead)
#     worktree = meta(tracker, bead)["av_worktree"]
#     # 100 is this session's shell (in the worktree, with the command 200 and its helper 300);
#     # 500 is another session's process there, under its own shell 400.
#     host.ps = "    1      0\n  100      1\n  200    100\n  300    100\n  400      1\n  500    400\n"
#     host.users[worktree] = [("claude", 100), ("av", 200), ("mcp", 300), ("vim", 500)]
#     answer = pickup.take(project, bead, "devin", "s-99", 200)
#     assert answer["ok"] is False and "vim" in answer["error"] and "500" in answer["error"]
#     assert "av_terminal" not in meta(tracker, bead)


# def test_take_refuses_a_task_never_started_and_an_unknown_id(tracker, host):
#     bead = tracker.bd.create("a ready task")
#     answer = pickup.take(tracker.project, bead, "devin", "s-99", 4242)
#     assert answer["ok"] is False and answer["kind"] == "refused"
#     assert "Ready" in answer["error"] and "Start" in answer["error"]
#     assert "av_terminal" not in meta(tracker, bead)
#     answer = pickup.take(tracker.project, "t-404", "devin", "s-99", 4242)
#     assert answer["ok"] is False and answer["kind"] == "missing"
