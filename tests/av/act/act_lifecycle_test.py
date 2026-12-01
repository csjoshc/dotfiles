"""act/lifecycle.py: a task's actions: Start, Trust and start, Stop, Resume, Try again, Cancel and Reopen, and the
agent a restarted server takes up again. The agents and the worktrees are kept in memory (Host), the tracker is
FakeBd, and gh and git answer through act.press.call."""

import copy
import os
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from act_support import URL, Host, Tracker, git, meta, opened, owners_passkey, shown, shown_view
from avlib import acp, act, board
from fake_bd import answer_writes, is_record


def test_start_runs_the_chosen_harness_and_refuses_an_unknown_or_missing_one(tracker: Tracker, host: Host):
    # New task chose omp: a Start that names no harness runs it, and the record says so.
    chose = tracker.bd.create("one task", metadata={"av_harness": "g-omp"})
    assert act.step(tracker.project, "start", chose).done
    assert host.agent(chose)["harness"] == "g-omp" and meta(tracker, chose)["av_harness"] == "g-omp"
    # A Start that names one runs that one instead, and a task that chose none runs the default.
    named, plain = tracker.bd.create("named"), tracker.bd.create("plain")
    assert act.step(tracker.project, "start", named, harness="devin").done
    assert act.step(tracker.project, "start", plain).done
    assert (host.agent(named)["harness"], host.agent(plain)["harness"]) == ("devin", "codex")
    # A name that is not a row, and a row that cannot start here, are refused with why, and nothing is made.
    host.rows["devin"].why = "devin is not installed"
    other = tracker.bd.create("other")
    before, worktrees = copy.deepcopy(tracker.bd.beads), dict(host.worktrees)
    for harness, why in (("nope", "'nope' is no harness av starts; one of codex, devin, g-omp"), ("devin", "devin cannot start here: devin is not installed")):
        answer = act.step(tracker.project, "start", other, harness=harness)
        assert (answer.done, answer.said) == (False, f"Nothing started: {why}.")
    assert tracker.bd.beads == before and host.worktrees == worktrees and len(host.agents) == 3
    with pytest.raises(act.Refused):
        act.step(tracker.project, "start", other, harness=["codex"])


def test_two_starts_make_one_worktree_and_one_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    answers: list[act.Answer] = []
    run = tracker.run

    # Both presses read the task as Ready; the second gets to bd first, while the first is on its way.
    def racing(project: Path, argv: list[str]) -> tuple[int, str]:
        if "--if-status" in argv and not answers:
            answer_writes(monkeypatch, run)
            answers.append(act.step(tracker.project, "start", bead))
        return run(project, argv)

    answer_writes(monkeypatch, racing)
    first = act.step(tracker.project, "start", bead)
    assert answers[0].done
    assert (first.done, first.said) == (False, f"{bead} already started: another press started it first.")
    assert list(host.worktrees) == [str(tracker.project / ".worktrees" / bead)] and len(host.agents) == 1
    assert tracker.bd.beads[bead]["status"] == "in_progress"


def test_a_start_whose_worktree_fails_puts_the_task_back(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.broken = "git worktree refused: fatal: invalid reference: origin/main"
    answer = act.step(tracker.project, "start", bead)
    assert (answer.done, answer.said) == (False, f"No worktree could be made, so {bead} is open again: {host.broken}")
    assert tracker.bd.beads[bead]["status"] == "open" and "av_branch" not in meta(tracker, bead)
    assert host.agents == {} and shown(tracker.project, bead) == "ready"


def test_a_failed_start_shows_its_cause_and_try_again_starts_it_again(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.fails = "Sign in to codex in a terminal, then try again."
    answer = act.step(tracker.project, "start", bead)
    assert not answer.done and host.fails == "" and "Sign in to codex in a terminal, then try again." in answer.said
    worktree = str(tracker.project / ".worktrees" / bead)
    # The worktree and the run stay, and the board says why the agent failed.
    assert list(host.worktrees) == [worktree] and meta(tracker, bead)["av_worktree"] == worktree
    assert "av_session" not in meta(tracker, bead) and shown(tracker.project, bead) == "failed"
    assert shown_view(tracker.project, bead)["label"] == "Failed: Sign in to codex in a terminal, then try again."
    assert act.step(tracker.project, "try_again", bead).done
    agent = host.agent(bead)
    assert agent["worktree"] == worktree and agent["texts"][0].startswith(f"Task {bead}: one task")
    assert meta(tracker, bead)["av_session"] == agent["session"] and shown(tracker.project, bead) == "working"
    # A turn that failed later sends its message again to the agent that still runs.
    host.failed[bead] = "the model is overloaded"
    assert act.step(tracker.project, "try_again", bead).done
    assert host.agent(bead)["texts"] == [agent["texts"][0]] * 2


def test_only_trust_and_start_starts_an_untrusted_repository(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.rows["codex"].offer = {"folder": str(tracker.project)}
    answer = act.step(tracker.project, "start", bead)
    assert (answer.done, answer.said) == (False, f"Nothing started: codex does not trust {tracker.project} yet: Trust and start asks first.")
    # The folder changed since the page showed it: refused, naming the new one.
    host.rows["codex"].offer = {"folder": "/elsewhere"}
    answer = act.step(tracker.project, "trust_start", bead, folder=str(tracker.project))
    assert not answer.done and "now asks to trust /elsewhere, not the folder shown" in answer.said
    assert host.agents == {} and host.worktrees == {} and tracker.bd.beads[bead]["status"] == "open"
    assert act.step(tracker.project, "trust_start", bead, folder="/elsewhere").done
    assert host.agent(bead)["trust"] is True
    # Another harness asks nothing: the task's Trust and start runs it with no trust passed.
    other = tracker.bd.create("other")
    assert act.step(tracker.project, "trust_start", other, harness="devin").done
    assert host.agent(other)["trust"] is False


def test_resume_without_the_session_starts_fresh_from_notes_and_diff_and_says_so(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task", notes="Half way: the parser is done.")
    assert act.step(tracker.project, "start", bead).done
    first = host.agent(bead)["session"]
    assert act.step(tracker.project, "stop", bead).done
    for gone in ("cannot", "lost"):
        if gone == "cannot":
            host.resumable = False
        else:
            host.resumable, host.lost = True, {meta(tracker, bead)["av_session"]}
            assert act.step(tracker.project, "stop", bead).done
        answer = act.step(tracker.project, "resume", bead)
        assert answer.done and "The conversation could not be continued" in answer.said and "a fresh agent was briefed" in answer.said
        fresh = host.agent(bead)
        assert fresh["session"] != first and meta(tracker, bead)["av_session"] == fresh["session"]
        brief = fresh["texts"][0]
        assert "Half way: the parser is done." in brief and "lib/thing.py | 4 ++--" in brief and "could not be continued" in brief
        first = fresh["session"]


def test_cancel_closes_the_pull_and_the_worktree_and_keeps_the_branch(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{bead}")  # the agent pushed its branch and opened a pull request
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": "https://example.test/pull/7", "headRefName": f"task/{bead}"})
    assert shown(tracker.project, bead) == "working"
    plan = act.cancel_plan(tracker.project, bead)
    worktree = str(tracker.project / ".worktrees" / bead)
    assert plan == {"agent": True, "pull": {"number": 7, "url": "https://example.test/pull/7"}, "worktree": worktree, "kept": [],
                    "branch": f"task/{bead}"}
    assert host.ran == [] and len(host.agents) == 1  # the plan reads, and runs nothing
    answer = act.step(tracker.project, "cancel", bead)
    assert answer.done and "Pull request #7 was closed." in answer.said
    assert host.agents == {} and host.ran == [["gh", "pr", "close", "7"]] and host.worktrees == {}
    assert f"task/{bead}" in host.branches and f"task/{bead}" in host.origin
    assert tracker.bd.beads[bead]["close_reason"] == board.CANCEL_REASON and shown(tracker.project, bead) == "cancelled"


def test_cancel_keeps_a_dirty_worktree_and_names_its_files(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    host.dirty[worktree] = ["lib/half.py", ".agent-local/notes.md"]
    assert act.cancel_plan(tracker.project, bead)["kept"] == ["lib/half.py", ".agent-local/notes.md"]
    answer = act.step(tracker.project, "cancel", bead)
    assert answer.done and "lib/half.py, .agent-local/notes.md" in answer.said
    assert list(host.worktrees) == [worktree] and shown(tracker.project, bead) == "cancelled"


def test_cancel_names_origin_only_when_it_has_the_branch(tracker: Tracker, host: Host):
    pushed, local = tracker.bd.create("pushed task"), tracker.bd.create("local task")
    for bead in (pushed, local):
        assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{pushed}")  # its agent pushed the branch; the other never did

    said = {bead: act.step(tracker.project, "cancel", bead).said for bead in (pushed, local)}

    assert f"Nothing was deleted on origin: task/{pushed} stays there too." in said[pushed]
    # The project's path is the test's directory, whose name holds the word: only the rest is read.
    assert "origin" not in said[local].replace(str(tracker.project), "") and f"its branch task/{local} was kept." in said[local]


@pytest.fixture()
def real_using() -> Callable[[Path], Any]:
    """act.lifecycle._using as it is, before the host fixture replaces it: ask for it ahead of `host`."""
    return act.lifecycle._using


@pytest.mark.parametrize("clean_up", ["merge", "cancel"])
def test_clean_up_keeps_a_worktree_a_process_still_uses(real_using, tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
                                                        clean_up: str):
    monkeypatch.setattr(act.lifecycle, "_using", real_using)
    bead = opened(tracker, host, monkeypatch)
    worktree = tracker.project / ".worktrees" / bead
    (worktree / "src").mkdir()
    # A shell the user left in the worktree, as one is left after quitting the agent it ran.
    user = subprocess.Popen(["sleep", "60"], cwd=worktree / "src")
    try:
        answer = act.merge(tracker.project, bead, 7, owners_passkey()) if clean_up == "merge" else act.step(tracker.project, "cancel", bead)
    finally:
        user.kill()
        user.wait()

    assert answer.done, answer.said
    assert list(host.worktrees) == [str(worktree)] and worktree.is_dir() and "was removed" not in answer.said
    assert f"sleep (pid {user.pid}) still runs in {worktree}" in answer.said
    # With that process gone, nothing keeps it.
    assert act.lifecycle._using(worktree) == []


def test_a_failed_agent_of_a_task_in_review_is_tried_again(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    sent = list(host.agent(bead)["texts"])
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})
    host.failed[bead] = "the model is overloaded"

    answer = act.step(tracker.project, "try_again", bead)

    assert answer.done and host.agent(bead)["texts"] == sent * 2 and shown(tracker.project, bead) == "in_review"
    # A Reply is not offered while it is failed: Try again is what reaches the agent.
    with pytest.raises(act.Refused, match=f"^{bead} is In review now; Reply is not one of its actions$"):
        act.reply(tracker.project, bead, "Go on.")


def test_resume_takes_a_handed_off_task_back(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    assert act.step(tracker.project, "terminal", bead).done

    answer = act.step(tracker.project, "resume", bead)

    assert answer.done and host.agent(bead)["session"] == session and host.agent(bead).get("resumed")
    assert "av_terminal" not in meta(tracker, bead) and shown(tracker.project, bead) == "working"


def test_the_origin_check_asks_the_projects_real_origin(tmp_path: Path):
    project, bare = tmp_path / "project", tmp_path / "origin.git"
    project.mkdir()
    git(project, "init", "--quiet", "-b", "main")
    git(project, "commit", "--quiet", "--allow-empty", "-m", "start")
    git(project, "branch", "task/p-1")
    git(tmp_path, "clone", "--quiet", "--bare", str(project), str(bare))  # origin holds main and task/p-1
    git(project, "branch", "task/p-2")  # made after the clone: origin never had it
    git(project, "remote", "add", "origin", str(bare))

    found = {branch: act.lifecycle._on_origin(project, branch) for branch in ("task/p-1", "task/p-2", "task/p")}

    assert found == {"task/p-1": True, "task/p-2": False, "task/p": False}
    git(project, "remote", "remove", "origin")
    assert act.lifecycle._on_origin(project, "task/p-1") is False  # no origin to ask holds nothing


# What bd refuses is said, and leaves no agent the board cannot reach.


def test_a_session_bd_will_not_record_ends_its_agent_and_says_so(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, capsys):
    bead = tracker.bd.create("one task")

    run = tracker.run

    def refuses_the_session(project: Path, argv: list[str]) -> tuple[int, str]:
        if any(word.startswith("av_session=") for word in argv):
            return 1, "Error: database is locked"
        return run(project, argv)

    answer_writes(monkeypatch, refuses_the_session)

    answer = act.step(tracker.project, "start", bead)

    # Stop, Reply and Cancel find a task's agent by the session in its record: one with none there is not left running.
    assert host.agents == {} and "av_session" not in meta(tracker, bead)
    assert not answer.done and "bd would not record its session (bd update refused: Error: database is locked)" in answer.said
    assert answer.said.endswith("Resume starts it again.") and shown(tracker.project, bead) == "stopped"
    assert f"av: {bead}: its agent was stopped" in capsys.readouterr().out
    # Once bd answers again, Resume starts a fresh agent, and its session is recorded.
    answer_writes(monkeypatch, run)
    assert act.step(tracker.project, "resume", bead).done
    assert meta(tracker, bead)["av_session"] == host.agent(bead)["session"] and shown(tracker.project, bead) == "working"


def test_a_run_bd_will_not_record_says_what_became_of_the_task(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    record = tracker.run
    locked = lambda project, argv: (1, "Error: database is locked") if is_record(argv) else record(project, argv)  # noqa: E731
    answer_writes(monkeypatch, locked)
    bead = tracker.bd.create("one task")

    answer = act.step(tracker.project, "start", bead)

    assert not answer.done and host.agents == {} and host.worktrees == {}
    assert f"so nothing was started, and {bead} is open again." in answer.said and tracker.bd.beads[bead]["status"] == "open"
    assert "was removed and its branch" in answer.said
    # A bd that will not set the task back either: the answer says it is still in progress, as the tracker has it.
    other = tracker.bd.create("other")
    stuck = lambda project, argv: (1, "Error: database is locked") if argv[-2:] == ["--if-status", "in_progress"] else locked(project, argv)  # noqa: E731
    answer_writes(monkeypatch, stuck)
    answer = act.step(tracker.project, "start", other)
    assert not answer.done and f"{other} is still in progress: bd could not set it back." in answer.said
    assert tracker.bd.beads[other]["status"] == "in_progress"


def test_a_hand_off_bd_will_not_forget_is_said(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    assert act.step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"

    run = tracker.run

    def keeps_the_hand_off(project: Path, argv: list[str]) -> tuple[int, str]:
        return (1, "Error: database is locked") if "--unset-metadata" in argv else run(project, argv)

    answer_writes(monkeypatch, keeps_the_hand_off)

    answer = act.step(tracker.project, "resume", bead)

    # The agent is back, and the answer says the record still reads handed off, and what forgets it.
    assert answer.done and host.agent(bead)["resumed"] and meta(tracker, bead)["av_terminal"] == "copied"
    assert "could not be forgotten (bd update refused: Error: database is locked)" in answer.said


def test_a_cancel_of_a_start_that_then_fails_stops_no_later_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    begun, over = threading.Event(), threading.Event()
    start, statuses = host.start, host.statuses

    def slow_then_refused(project, task, worktree, brief, harness, trust=False, on_change=None, on_alive=None):
        begun.set()
        over.wait(5)
        return acp.Refusal("Sign in to codex in a terminal, then try again.")

    monkeypatch.setattr(acp, "start", slow_then_refused)
    monkeypatch.setattr(acp, "statuses", lambda project: statuses(project) | ({} if over.is_set() else {bead: {"status": "starting"}}))
    answers: list[act.Answer] = []
    # The Start press answers once its start is over, so when its thread ends the start has come to nothing.
    press = threading.Thread(target=lambda: answers.append(act.step(tracker.project, "start", bead)))
    press.start()
    assert begun.wait(5)

    cancelled = act.step(tracker.project, "cancel", bead)

    assert cancelled.done and "Its agent was still starting: it is stopped once it has started." in cancelled.said
    over.set()
    press.join(5)
    assert [a.done for a in answers] == [False] and "Sign in to codex" in answers[0].said and host.agents == {}
    # The cancellation ended with the start it was for: the agent a later Resume starts keeps running.
    monkeypatch.setattr(acp, "start", start)
    assert act.step(tracker.project, "reopen", bead).done
    resumed = act.step(tracker.project, "resume", bead)
    assert resumed.done and "a fresh agent was briefed" in resumed.said
    assert meta(tracker, bead)["av_session"] == host.agent(bead)["session"] and shown(tracker.project, bead) == "working"


# Every test above this loop starts no process but the one that reads a real repository (its origin) and the one
# that leaves a real process in a worktree: the loop marks the rest `pure`, and not the test that follows it.
for _name, _test in list(globals().items()):
    if _name.startswith("test_") and _name not in ("test_the_origin_check_asks_the_projects_real_origin",
                                                   "test_clean_up_keeps_a_worktree_a_process_still_uses"):
        pytest.mark.pure(_test)


def test_a_reattached_agent_keeps_its_heartbeat(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.lifecycle, "_now", lambda: tracker.bd.now)
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    held = host.agent(bead)
    host.end_all()  # the server hands over: every agent it held ends
    changed: list[Path] = []

    got = act.reattach(tracker.project, bead, held["harness"], held["session"], Path(held["worktree"]), changed.append)

    assert got == "load"
    back = host.agent(bead)
    assert back["session"] == held["session"] and back["texts"] == [""]  # continued with no prompt
    tracker.bd.pass_time(minutes=61)
    before = tracker.bd.beads[bead]["updated_at"]
    back["alive"](bead)
    assert tracker.bd.beads[bead]["updated_at"] != before
    assert meta(tracker, bead)["av_touched"] == tracker.bd.now.isoformat()


def test_a_mac_is_asked_libproc_for_the_processes_in_a_worktree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The Mac reads what lsof's `-d cwd` reads, through libproc: only this machine's suites can run it."""
    worktree = (tmp_path / "one").resolve()
    (worktree / "src").mkdir(parents=True)
    monkeypatch.setattr(act.lifecycle.sys, "platform", "darwin")
    monkeypatch.setattr(act.lifecycle, "_mac_processes", lambda: [
        (os.getpid(), "python", str(worktree)),  # this server itself, which never keeps its own worktree
        (5150, "codex", str(worktree / "src")),  # a TUI an attach command left running in it
        (5151, "vim", str(tmp_path.resolve())),  # beside it, not in it
        (5152, "sleep", str(worktree) + "sibling"),  # a name that shares its prefix
    ])
    assert act.lifecycle._using(worktree) == [("codex", 5150)]


def test_a_mac_that_cannot_load_libproc_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def missing() -> list[tuple[int, str, str]]:
        raise OSError("dlopen(libproc.dylib): no such file")

    monkeypatch.setattr(act.lifecycle.sys, "platform", "darwin")
    monkeypatch.setattr(act.lifecycle, "_mac_processes", missing)
    assert act.lifecycle._using(tmp_path) == "av could not list the processes that work in it: dlopen(libproc.dylib): no such file"


@pytest.mark.pure
@pytest.mark.parametrize("counts", [[0], [20, -1], [20, 0]])
def test_a_failed_mac_process_list_never_proves_a_worktree_idle(monkeypatch, tmp_path, counts):
    lib = MagicMock()
    lib.proc_listallpids.side_effect = counts + [0]
    monkeypatch.setattr(act.lifecycle.sys, "platform", "darwin")
    monkeypatch.setattr(act.lifecycle.ctypes, "CDLL", lambda *args: lib)
    assert isinstance(act.lifecycle.using(tmp_path), str)


def test_a_platform_with_no_process_scan_names_itself(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(act.lifecycle.sys, "platform", "win32")
    assert act.lifecycle._using(tmp_path) == "av cannot see which processes work in it on win32"
