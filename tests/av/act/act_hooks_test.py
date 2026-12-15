"""act/hooks.py: the four lists of listeners and who tells each: a status change, a task's end at a Cancel or a
merge, a Reopen and a look at the board; with the modules wired into them and act/sent.py. The agents
and the worktrees are kept in memory (Host), and a test that takes `agents` runs acp itself over a fake agent."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from act_support import Agents, Host, Tracker, opened, owners_passkey
from avlib import procs
from avlib.act import autocontinue, behind, hooks, landing, owed, plans, press, review, sent, takeback
from avlib.act.landing import step
from avlib.board import live, paths
from fake_bd import answer_writes

pytestmark = pytest.mark.pure

# What a task's agent shows while its WAIT turn is held (fake_acp.py): the status acp holds until the turn is let go.
HELD = {"status": "working", "detail": "Run the tests again"}


def test_a_status_change_tells_the_listeners_after_the_refresh_is_asked(tracker: Tracker, agents: Agents,
                                                                        monkeypatch: pytest.MonkeyPatch):
    events: list[tuple] = []  # what was asked and what was told, as each happened

    def listener(project: Path, key: str, status: dict | None) -> None:
        if project == tracker.project:  # the hooks thread may still carry a change another test's agent told
            events.append(("told", key, status))

    monkeypatch.setattr(hooks, "STATUS", [listener])
    bead = tracker.bd.create("WAIT for the tests")

    assert step(tracker.project, "start", bead, changed=lambda project: events.append(("asked", project))).done
    agents.until("the listener hears the held turn", lambda: ("told", bead, HELD) in events)
    assert agents.status(bead) == HELD
    assert step(tracker.project, "stop", bead).done
    agents.until("the listener hears the task has no agent", lambda: ("told", bead, None) in events)

    # Each change asked for the refresh of this project before its listeners were told.
    heard = list(events)
    assert {event for event in heard if event[0] == "asked"} == {("asked", tracker.project)}
    asked = told = 0
    for event in heard:
        asked, told = asked + (event[0] == "asked"), told + (event[0] == "told")
        assert told <= asked, heard
    # The task has no agent now, and that is the last thing told of it.
    assert heard[-1] == ("told", bead, None) and agents.status(bead) == {}


def test_a_slow_status_listener_holds_no_agent_and_hears_changes_in_order(tracker: Tracker, agents: Agents,
                                                                          monkeypatch: pytest.MonkeyPatch):
    heard: list[dict | None] = []
    waits, let_go, ended = threading.Event(), threading.Event(), threading.Event()

    def slow(project: Path, key: str, status: dict | None) -> None:
        if project != tracker.project:
            return
        heard.append(status)
        if status == HELD and not waits.is_set():
            waits.set()
            let_go.wait(5)
            ended.set()

    monkeypatch.setattr(hooks, "STATUS", [slow])
    bead = tracker.bd.create("WAIT for the tests")
    try:
        assert step(tracker.project, "start", bead).done
        assert waits.wait(5), "the listener was not told of the held turn"
        # The next change is told while the listener still waits: the Stop answers, and its change is not heard yet.
        stopped = step(tracker.project, "stop", bead)
        assert stopped.done and agents.status(bead) == {}
        assert not ended.is_set() and heard[-1] == HELD
    finally:
        let_go.set()
    agents.until("the listener hears the task has no agent", lambda: heard[-1] is None)
    assert heard[-2:] == [HELD, None]



def test_a_status_list_replaced_while_the_teller_waits_hears_the_next_change(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch):
    old: list[str] = []
    new: list[str] = []
    told_old, told_new = threading.Event(), threading.Event()

    def listener(where: list[str], told: threading.Event) -> Callable[[Path, str, dict | None], None]:
        def hear(project: Path, key: str, status: dict | None) -> None:
            if project == tmp_path:  # the hooks thread may still carry a change another test's agent told
                where.append(key)
                told.set()

        return hear

    monkeypatch.setattr(hooks, "STATUS", [listener(old, told_old)])
    # Two changes, one of which the teller may tell to the list it already held: the second leaves it waiting
    # on an empty queue, the list for the next change read or not.
    press.status_changed(tmp_path, "one", None)
    press.status_changed(tmp_path, "two", None)
    assert told_old.wait(5), "the first listener was not told"
    # The teller reads the listener list for each change: wait until it has told the old list
    # of "two", so "three" (told after the replacement) is the first change read fresh.
    deadline = time.monotonic() + 5
    while "two" not in old and time.monotonic() < deadline:
        time.sleep(0.01)
    assert "two" in old, "the first listener was not told of the second change"
    monkeypatch.setattr(hooks, "STATUS", [listener(new, told_new)])

    press.status_changed(tmp_path, "three", None)

    assert told_new.wait(5), "the listener of the replaced list was not told"
    assert "three" not in old, old



def test_a_cancel_tells_the_ended_listeners_in_order(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    told: list[tuple] = []

    def first(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        told.append(("first", project, issue["id"], issue["status"], how, kept))
        return ["The first heard the end.", "It had more to say."]

    def second(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        told.append(("second", project, issue["id"], issue["status"], how, kept))
        return ["The second heard the end."]

    monkeypatch.setattr(hooks, "ENDED", [first, second])
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = tracker.project / ".worktrees" / bead

    answer = step(tracker.project, "cancel", bead)

    # The row is the one the press read, before it closed the task.
    assert told == [(who, tracker.project, bead, "in_progress", "cancel", "") for who in ("first", "second")]
    own = f"{bead} was cancelled. Its agent was stopped. The worktree at {worktree} was removed; its branch task/{bead} was kept."
    assert (answer.done, answer.said) == (True, f"{own} The first heard the end. It had more to say. The second heard the end.")



def test_a_merge_tells_the_ended_listeners_after_the_fast_forward(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    told: list[tuple] = []

    def heard(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        # With what the merge had done by then: the worktrees left, and the last call git or gh got.
        told.append((project, issue["id"], how, kept, dict(host.worktrees), host.ran[-1]))
        return ["The listener heard the merge."]

    monkeypatch.setattr(hooks, "ENDED", [heard])
    bead = opened(tracker, host, monkeypatch)

    answer = landing.merge(tracker.project, bead, 7, owners_passkey())

    # The clean-up removed the worktree, and the fast-forward asked its first question, which finds no checkout here.
    assert told == [(tracker.project, bead, "merge", "", {}, ["git", "worktree", "list", "--porcelain"])]
    assert answer.done and answer.said.startswith("Merged pull request #7. Its agent was stopped. ")
    assert answer.said.endswith("primary checkout: not a git repository. The listener heard the merge.")



@pytest.mark.parametrize(
    ("how", "stayed", "kept"),
    [
        ("cancel", "a process works in it", "process"),
        ("cancel", "its processes cannot be listed", "process"),
        ("cancel", "files are not committed", "files"),
        ("cancel", "", ""),
        ("merge", "a process works in it", "process"),
        ("merge", "its processes cannot be listed", "process"),
        ("merge", "files are not committed", "files"),
        ("merge", "its agent would not end", "agent"),
        ("merge", "", ""),
    ],
)
def test_kept_says_why_the_worktree_stayed(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, how, stayed, kept):
    told: list[tuple[str, str]] = []

    def heard(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        told.append((how, kept))
        return []

    monkeypatch.setattr(hooks, "ENDED", [heard])
    bead = opened(tracker, host, monkeypatch)
    worktree = str(tracker.project / ".worktrees" / bead)
    if stayed == "a process works in it":
        host.users[worktree] = [("zsh", 5150)]
    elif stayed == "its processes cannot be listed":
        monkeypatch.setattr(procs, "users", lambda worktree: "av could not list the processes that work in it")
    elif stayed == "files are not committed":
        host.dirty[worktree] = ["lib/half.py"]
    elif stayed == "its agent would not end":
        host.outliving.add(4242)  # the pid Host's release answers

    answer = landing.merge(tracker.project, bead, 7, owners_passkey()) if how == "merge" else step(tracker.project, "cancel", bead)

    assert answer.done, answer.said
    assert told == [(how, kept)]
    # It names a cause exactly when the worktree is still there.
    assert (worktree in host.worktrees) == bool(stayed)



def test_a_press_that_ended_nothing_tells_no_one(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    told: list[str] = []

    def heard(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        told.append(how)
        return ["It was heard."]

    monkeypatch.setattr(hooks, "ENDED", [heard])
    bead = opened(tracker, host, monkeypatch)
    # gh refuses the merge: nothing merged.
    host.merge_refused = "X Pull request #7 is not mergeable"
    merged = landing.merge(tracker.project, bead, 7, owners_passkey())
    assert (merged.done, merged.said) == (False, "Not merged. X Pull request #7 is not mergeable")
    # bd refuses the close: the task is not cancelled, whatever the Cancel did before it.
    bd = tracker.run
    answer_writes(monkeypatch, lambda project, argv: (1, "the database is locked") if argv[1] == "close" else bd(project, argv))
    cancelled = step(tracker.project, "cancel", bead)
    assert not cancelled.done and cancelled.said.endswith(" The task was not closed: the database is locked")

    assert told == [] and tracker.bd.beads[bead]["status"] == "in_progress"
    # The listener was there all along: a Cancel that closes its task is the first end it hears of.
    answer_writes(monkeypatch, bd)
    assert step(tracker.project, "cancel", tracker.bd.create("other task")).done and told == ["cancel"]



def test_a_reopen_tells_the_reopened_listeners(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    told: list[tuple] = []

    def heard(project: Path, issue: dict) -> list[str]:
        told.append((project, issue["id"], issue["status"]))
        return ["The listener heard the reopen."]

    monkeypatch.setattr(hooks, "REOPENED", [heard])
    # One task whose worktree comes back, one whose branch is gone so it cannot, and one that never started.
    back, lost, never = (tracker.bd.create(title) for title in ("comes back", "branch gone", "never started"))
    for bead in (back, lost):
        assert step(tracker.project, "start", bead).done
    for bead in (back, lost, never):
        assert step(tracker.project, "cancel", bead).done
    host.branches.discard(f"task/{lost}")

    said = {bead: step(tracker.project, "reopen", bead) for bead in (back, lost, never)}

    # The row is the one the press read, before it opened the task again.
    assert told == [(tracker.project, bead, "closed") for bead in (back, lost, never)]
    assert all(answer.done for answer in said.values())
    assert said[back].said == (f"{back} is open again. Its worktree was brought back on task/{back}. "
                               "It shows Stopped: Resume continues its agent. The listener heard the reopen.")
    assert said[lost].said == (f"{lost} is open again, but its worktree could not be brought back from task/{lost}: task/{lost} is "
                               "neither a branch here nor one origin gave. Resume tries again. The listener heard the reopen.")
    assert said[never].said == f"{never} is open again and Ready: it never started. The listener heard the reopen."



def test_a_look_reaches_the_looked_listeners_through_seen(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    looked: list[tuple] = []
    monkeypatch.setattr(hooks, "LOOKED", [lambda project, data, changed: looked.append((project, data, changed))])
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    shaped: list[dict] = []

    def changed(project: Path) -> None:
        raise AssertionError("no listener here asks for a refresh")

    def seen(data: dict) -> None:
        shaped.append(data)
        hooks.settle(tracker.project, data, changed)

    # The real refresh under the tracker fixture's stand-in, which takes no `seen` of its own.
    real_refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    assert real_refresh(tracker.project, now=tracker.bd.now, seen=seen) == paths.page_path(tracker.project)

    [(project, data, handed)] = looked
    assert project == tracker.project and data is shaped[0] and handed is changed
    assert [i["id"] for i in data["issues"]] == [bead] and data["agents"] == {bead: {"status": "working"}}



def test_a_listener_that_raises_changes_no_answer_and_is_logged(tracker: Tracker, agents: Agents, monkeypatch: pytest.MonkeyPatch,
                                                                capsys: pytest.CaptureFixture[str]):
    told: list[tuple] = []

    def broken(*args: object) -> None:
        raise RuntimeError("the listener broke")

    def status(project: Path, key: str, status: dict | None) -> None:
        if project == tracker.project:  # the hooks thread may still carry a change another test's agent told
            told.append(("STATUS", key, status))

    def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
        told.append(("ENDED", issue["id"], how, kept))
        return ["The end was heard."]

    def reopened(project: Path, issue: dict) -> list[str]:
        told.append(("REOPENED", issue["id"]))
        return ["The reopen was heard."]

    def looked(project: Path, data: dict, changed: object) -> None:
        told.append(("LOOKED", [i["id"] for i in data["issues"]]))

    for name, after in (("STATUS", status), ("ENDED", ended), ("REOPENED", reopened), ("LOOKED", looked)):
        monkeypatch.setattr(hooks, name, [broken, after])
    bead = tracker.bd.create("one task")
    worktree = tracker.project / ".worktrees" / bead

    assert step(tracker.project, "start", bead).done
    agents.until("the brief's turn ends", lambda: ("STATUS", bead, {"status": "idle"}) in told)
    cancelled = step(tracker.project, "cancel", bead)
    agents.until("the listener hears the task has no agent", lambda: ("STATUS", bead, None) in told)
    back = step(tracker.project, "reopen", bead)
    real_refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    real_refresh(tracker.project, now=tracker.bd.now, seen=lambda data: hooks.settle(tracker.project, data, lambda project: None))

    # Each press answers as it does with the listener after the broken one alone.
    own = f"{bead} was cancelled. Its agent was stopped. The worktree at {worktree} was removed; its branch task/{bead} was kept."
    assert (cancelled.done, cancelled.said) == (True, f"{own} The end was heard.")
    own = f"{bead} is open again. Its worktree was brought back on task/{bead}. It shows Stopped: Resume continues its agent."
    assert (back.done, back.said) == (True, f"{own} The reopen was heard.")
    assert [heard for heard in told if heard[0] != "STATUS"] == [("ENDED", bead, "cancel", ""), ("REOPENED", bead), ("LOOKED", [bead])]
    logged = capsys.readouterr().out.splitlines()
    for name in ("STATUS", "ENDED", "REOPENED", "LOOKED"):
        assert any(name in line and "the listener broke" in line for line in logged), (name, logged)



def test_the_package_wires_the_listeners_in_one_order():
    assert hooks.STATUS == [sent.status, review.status, autocontinue.status]
    assert hooks.ENDED == [review.ended, behind.ended, plans.ended, owed.ended, sent.ended]
    assert hooks.REOPENED == [plans.reopened, owed.reopened]
    assert hooks.LOOKED == [takeback.looked, owed.looked]




def test_sent_keeps_the_last_text_of_each_task(tmp_path: Path):
    sent.keep(tmp_path, "t-1", "the brief")
    sent.keep(tmp_path, "t-1", "a reply")
    sent.keep(tmp_path, "t-2", "another brief")
    assert (sent.last(tmp_path, "t-1"), sent.last(tmp_path, "t-2")) == ("a reply", "another brief")
    # Another task, and the same bead of another project, have none.
    assert sent.last(tmp_path, "t-3") is None and sent.last(tmp_path / "other", "t-1") is None



def test_a_merge_drops_the_kept_text_and_failure_of_its_task(tracker: Tracker, host: Host):
    # The end's listener of sent.py is wired too: a failure kept for Try again goes with the merged task.
    bead = tracker.bd.create("one task")
    sent.keep(tracker.project, bead, "do the thing")
    sent.status(tracker.project, bead, {"status": "failed", "cause": "boom"})
    hooks.task_ended(tracker.project, tracker.bd.beads[bead], "merge", "")
    assert (sent.last(tracker.project, bead), sent.cause(tracker.project, bead)) == (None, "")

