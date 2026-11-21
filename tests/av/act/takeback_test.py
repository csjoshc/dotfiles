"""act/takeback.py: when the terminal a task was handed to ends, the board takes the conversation back and
continues it. A look at the board (`act.settle`, with what the look read) watches each task Copy attach command
handed off: a process seen in its worktree marks the hand-off attached, and an attached hand-off whose worktree
no process works in any more is forgotten and its session resumed, on a thread of its own. `host` keeps runs,
the tracker and the processes of each worktree (`host.users`) in memory, and `agents` runs the real acp over a
fake agent per bead. Pure: no process and no terminal starts."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from act_support import URL, Agents, Host, Tracker, meta, shown
from avlib import acp, act, board, runs
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure

TUI = ("codex", 4242)  # the terminal's agent, as the process check names it
SHELL = ("zsh", 4243)  # a shell the user opened in the worktree
TEXT = "The terminal session on this task ended. Continue the task where you left off."


def until(what: str, held: Callable[[], bool]) -> None:
    end = time.monotonic() + 5
    while not held():
        assert time.monotonic() < end, f"not within 5 s: {what}"
        time.sleep(0.005)


def read(tracker: Tracker) -> dict:
    """What a look at the board reads now."""
    got = board.collect(tracker.project, now=tracker.bd.now)
    assert got is not None
    return got[1]


def label(tracker: Tracker, bead: str) -> str:
    """What the task's chip says of the tracker and the agents as they are now, whatever page is written."""
    data = read(tracker)
    issue = next(i for i in data["issues"] if i["id"] == bead)
    return board.label(issue, data, board.task_state(issue, data))


def look(tracker: Tracker, data: dict | None = None) -> None:
    """The server looks at the board: what it read (`data`, else what the tracker holds now) is told to the
    look listeners, with the refresh a press asks for."""
    act.settle(tracker.project, read(tracker) if data is None else data, act.press._show)


def _left(before: set[threading.Thread]) -> set[threading.Thread]:
    """The threads started since `before` that still run. The one thread that tells the status listeners
    (act/hooks.py) starts at the first change and lives on: it is none of a test's."""
    return set(threading.enumerate()) - before - {act.hooks._TELLER}


@contextmanager
def finished() -> Iterator[None]:
    """Leave once every thread started inside has ended: whatever a look left running is over. For the tests
    over `host` alone, where no agent's threads run on."""
    before = set(threading.enumerate())
    yield
    until("the threads a look started end", lambda: not _left(before))


@pytest.fixture(autouse=True)
def nothing_left_running() -> Iterator[None]:
    """A take-back runs on a thread of its own: a test is over once every thread started in it has ended, the
    agents' own included (the `agents` fixture ends them first), so none reaches into the next test."""
    before = set(threading.enumerate())
    yield
    until("the threads the test started end", lambda: not _left(before))


def handed(tracker: Tracker, host: Host, marker: str = "copied") -> tuple[str, str]:
    """A started task whose conversation Copy attach command handed to a terminal, the board's agent let go:
    (the bead, its worktree). `marker` is what its record says of the hand-off: `copied`, as the press wrote
    it, or the value a test asks for in its place."""
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    assert act.step(tracker.project, "terminal", bead).done
    assert meta(tracker, bead)["av_terminal"] == "copied" and host.agents == {}
    tracker.bd.beads[bead]["metadata"]["av_terminal"] = marker
    return bead, str(tracker.project / ".worktrees" / bead)


def handed_idle(tracker: Tracker, agents: Agents, fake: FakeAgent | None = None) -> tuple[str, str, FakeAgent]:
    """The same over the real acp: the task's fake agent ended its brief's turn, then Copy attach command let it
    go. (the bead, its worktree, its fake agent)."""
    bead = tracker.bd.create("one task")
    if fake is not None:
        agents.fakes[bead] = fake
    assert act.step(tracker.project, "start", bead).done
    agents.until("the brief's turn ends", lambda: agents.status(bead) == {"status": "idle"})
    assert act.step(tracker.project, "terminal", bead).done
    assert meta(tracker, bead)["av_terminal"] == "copied" and not acp.holds(meta(tracker, bead)["av_session"])
    return bead, str(tracker.project / ".worktrees" / bead), agents.fakes[bead]


@pytest.fixture()
def writes(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every bd call the run record's writer made, in order: the hand-off's marker is written nowhere else."""
    made: list[list[str]] = []
    run = runs._run

    def recorded(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        made.append(argv)
        return run(cwd, argv, timeout)

    # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, printed): its bd calls.
    monkeypatch.setattr(runs, "_run", recorded)
    return made


@pytest.fixture()
def resumes(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The text of each resume asked of acp, in order, each answered as the host answers it."""
    asked: list[str] = []

    def counted(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
        asked.append(text)
        return host.resume(project, task, worktree, held, harness, text, on_change, on_alive)

    # contract: av/avlib/acp/__init__.py, resume(project, bead, worktree, session, harness, text, on_change, on_alive) -> (session, how) | Refusal.
    monkeypatch.setattr(acp, "resume", counted)
    return asked


@pytest.fixture()
def refused(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A resume that is refused with the conversation kept, as a session/resume that had no answer leaves it:
    the task failed with the cause, and nothing says the conversation is gone. The text of each resume asked."""
    asked: list[str] = []

    def transient(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
        asked.append(text)
        host.failed[task] = "session/resume had no answer in 120 s"
        return acp.Refusal(host.failed[task])

    # contract: av/avlib/acp/__init__.py, resume(project, bead, worktree, session, harness, text, on_change, on_alive) -> (session, how) | Refusal.
    monkeypatch.setattr(acp, "resume", transient)
    return asked


@pytest.mark.parametrize("marker", ["copied", "cut"])
def test_a_terminal_seen_in_the_worktree_marks_the_hand_off_attached(tracker: Tracker, host: Host, writes: list[list[str]], marker: str):
    bead, worktree = handed(tracker, host, marker)
    writes.clear()
    # The command was pasted: the TUI it starts works in the task's worktree.
    host.users[worktree] = [TUI]

    with finished():
        look(tracker)

    assert meta(tracker, bead)["av_terminal"] == "attached"
    # One write, and no agent: the terminal has the conversation.
    assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]] and host.agents == {}
    # The next look finds it attached and the TUI still there: nothing more is written.
    with finished():
        look(tracker)
    assert len(writes) == 1 and host.agents == {}


def test_the_board_takes_the_conversation_back_when_the_terminal_ends(tracker: Tracker, host: Host, agents: Agents):
    # The fake holds the turn the terminal-ended text starts, so the task is seen at work on it.
    held = FakeAgent(session="sess-held", turns={"Continue": lambda fake, process: fake.held()})
    bead, worktree, fake = handed_idle(tracker, agents, held)
    session = meta(tracker, bead)["av_session"]
    assert label(tracker, bead) == "Handed to a terminal"
    # The command is pasted, and a look sees the TUI at work in the worktree.
    host.users[worktree] = [TUI]
    look(tracker)
    assert meta(tracker, bead)["av_terminal"] == "attached" and len(fake.spawned) == 1
    # The TUI quits: nothing works in the worktree any more.
    host.users[worktree] = []

    look(tracker)

    agents.until("the task's session is prompted again", lambda: len(fake.prompts()) == 2)
    # Its own conversation is continued with the words the code holds: no new session, and no brief again.
    assert fake.prompts()[1] == act.takeback.TERMINAL_ENDED_TEXT == TEXT
    continued = [params["sessionId"] for method, params in fake.seen if method in ("session/resume", "session/load")]
    assert continued == [session] and fake.methods().count("session/new") == 1
    assert "av_terminal" not in meta(tracker, bead) and meta(tracker, bead)["av_session"] == session
    # The task works on, and Stop ends it as it ends any running task.
    agents.until("the task is at work", lambda: label(tracker, bead).startswith("Working"))
    assert act.step(tracker.project, "stop", bead).done and not acp.holds(session)
    assert label(tracker, bead) == "Stopped"
    # The hand-off was taken back once: a look after the Stop starts nothing.
    look(tracker)
    assert len(fake.spawned) == 2 and not acp.holds(session)


def test_a_command_never_pasted_is_left_alone(tracker: Tracker, host: Host, writes: list[list[str]]):
    # red-first: exempt preservation; a command copied and never pasted changed nothing before the watch either.
    bead, _ = handed(tracker, host)
    writes.clear()
    calls = len(tracker.calls)

    for _ in range(3):
        with finished():
            look(tracker)

    assert writes == [] and len(tracker.calls) == calls and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "copied" and shown(tracker.project, bead) == "stopped"


def test_a_taken_task_is_not_watched(tracker: Tracker, host: Host, writes: list[list[str]]):
    # red-first: exempt preservation; a task taken through av tb was left alone before the watch either.
    bead, worktree = handed(tracker, host, "taken")
    writes.clear()
    calls = len(tracker.calls)

    # The session a take bound need not work in the worktree: seen there or not, its end is not told from it.
    for users in ([TUI], [], [TUI], []):
        host.users[worktree] = users
        with finished():
            look(tracker)

    assert writes == [] and len(tracker.calls) == calls and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "taken"


def test_a_refused_take_back_is_not_tried_again(tracker: Tracker, host: Host, refused: list[str],
                                                capsys: pytest.CaptureFixture[str]):
    bead, _ = handed(tracker, host, "attached")
    session = meta(tracker, bead)["av_session"]

    with finished():
        look(tracker)

    # The hand-off is forgotten whatever the resume answered, since the terminal is gone. The conversation is
    # kept and no fresh agent starts: the task is as any refused Resume leaves it, and the log says so.
    assert refused == [TEXT] and host.agents == {}
    assert "av_terminal" not in meta(tracker, bead) and meta(tracker, bead)["av_session"] == session
    assert shown(tracker.project, bead) == "failed"
    said = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {bead}: ")]
    assert len(said) == 1 and "Nothing resumed: session/resume had no answer in 120 s" in said[0]
    # The next looks start nothing: Try again is the user's.
    for _ in range(2):
        with finished():
            look(tracker)
    assert refused == [TEXT] and host.agents == {}


def test_a_hand_off_is_left_alone_when_processes_cannot_be_listed(tracker: Tracker, host: Host, writes: list[list[str]],
                                                                  resumes: list[str], monkeypatch: pytest.MonkeyPatch):
    copied, _ = handed(tracker, host)
    attached, _ = handed(tracker, host, "attached")
    writes.clear()
    calls = len(tracker.calls)
    listed = act.lifecycle._using
    # contract: av/avlib/act/lifecycle.py, _using(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree, or why they cannot be listed.
    monkeypatch.setattr(act.lifecycle, "_using", lambda worktree: "av could not list the processes that work in it")

    for _ in range(2):
        with finished():
            look(tracker)

    # Neither a terminal at work nor one that ended can be told: nothing is written, and no agent starts.
    assert writes == [] and len(tracker.calls) == calls and resumes == [] and host.agents == {}
    assert (meta(tracker, copied)["av_terminal"], meta(tracker, attached)["av_terminal"]) == ("copied", "attached")
    # Once they can be listed again and none is there, the hand-off a terminal took up is taken back.
    monkeypatch.setattr(act.lifecycle, "_using", listed)
    with finished():
        look(tracker)
    assert resumes == [TEXT] and host.agent(attached)["resumed"] and "av_terminal" not in meta(tracker, attached)
    assert meta(tracker, copied)["av_terminal"] == "copied"


def test_nothing_is_taken_back_while_a_process_stays_in_the_worktree(tracker: Tracker, host: Host, agents: Agents):
    bead, worktree, fake = handed_idle(tracker, agents)
    session = meta(tracker, bead)["av_session"]
    host.users[worktree] = [TUI, SHELL]
    look(tracker)
    assert meta(tracker, bead)["av_terminal"] == "attached"
    # The TUI quits, and a shell the user opened in the worktree stays: it counts as the terminal still.
    host.users[worktree] = [SHELL]

    for _ in range(2):
        look(tracker)

    # A Resume is refused for that same process, and the hand-off stays as it was for both.
    answer = act.step(tracker.project, "resume", bead)
    assert not answer.done and "zsh (pid 4243) still runs in" in answer.said
    assert meta(tracker, bead)["av_terminal"] == "attached" and len(fake.spawned) == 1 and not acp.holds(session)
    # The shell leaves: the next look takes the conversation back.
    host.users[worktree] = []
    look(tracker)
    agents.until("the task's session is prompted again", lambda: len(fake.prompts()) == 2)
    assert fake.prompts()[1] == TEXT and "av_terminal" not in meta(tracker, bead)
    assert fake.methods().count("session/new") == 1 and len(fake.spawned) == 2
    agents.until("the turn of the take-back ends", lambda: agents.status(bead) == {"status": "idle"})


def test_a_look_never_waits_for_an_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    asked, answer = threading.Event(), threading.Event()

    def slow(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
        asked.set()
        assert answer.wait(10)
        return host.resume(project, task, worktree, held, harness, text, on_change, on_alive)

    # contract: av/avlib/acp/__init__.py, resume(project, bead, worktree, session, harness, text, on_change, on_alive) -> (session, how) | Refusal.
    monkeypatch.setattr(acp, "resume", slow)

    with finished():
        looking = threading.Thread(target=look, args=(tracker,), daemon=True)
        looking.start()
        try:
            assert asked.wait(5), "the take-back never asked for the task's session"
            # The agent has not answered and the look is over: one that waited for the session would
            # still be inside the wait a Resume press gives it.
            looking.join(5)
            assert not looking.is_alive() and host.agents == {}
        finally:
            answer.set()
    assert host.agent(bead)["texts"] == [TEXT]


def test_two_looks_at_once_take_the_conversation_back_once(tracker: Tracker, host: Host, resumes: list[str],
                                                         monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    run = runs._run
    forgetting, answer = threading.Event(), threading.Event()

    def slow_once(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if "--unset-metadata" in argv and not forgetting.is_set():
            forgetting.set()
            assert answer.wait(10)
        return run(cwd, argv, timeout)

    # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, printed): its bd calls.
    monkeypatch.setattr(runs, "_run", slow_once)
    # Two rounds read the same hand-off before either acted on it.
    first, second = read(tracker), read(tracker)

    with finished():
        look(tracker, first)
        try:
            assert forgetting.wait(5), "the take-back never asked bd to forget the hand-off"
            # The second comes while bd still holds the first one's write: the tracker reads attached to it too.
            with finished():
                look(tracker, second)
        finally:
            answer.set()
    # And one comes after, with what it read before the take-back: the task it reads now is no hand-off.
    with finished():
        look(tracker, second)

    assert resumes == [TEXT] and host.agent(bead)["texts"] == [TEXT]
    assert "av_terminal" not in meta(tracker, bead) and shown(tracker.project, bead) == "working"


def test_a_terminal_started_again_since_the_look_is_not_taken_from(tracker: Tracker, host: Host, resumes: list[str],
                                                                   monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    listed: list[Path] = []

    def pasted_again(worktree: Path) -> list[tuple[str, int]]:
        # Nothing works there when the look lists the processes, and the command is pasted again right after.
        listed.append(worktree)
        return [] if len(listed) == 1 else [TUI]

    # contract: av/avlib/act/lifecycle.py, _using(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree.
    monkeypatch.setattr(act.lifecycle, "_using", pasted_again)

    with finished():
        look(tracker)

    # The take-back lists them again before it writes: the hand-off stays on record, and nothing is resumed.
    assert resumes == [] and host.agents == {} and meta(tracker, bead)["av_terminal"] == "attached"
    # That terminal ends too: the next look takes the conversation back.
    monkeypatch.setattr(act.lifecycle, "_using", lambda worktree: [])
    with finished():
        look(tracker)
    assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead)


def test_a_task_cancelled_since_the_look_is_not_resumed(tracker: Tracker, host: Host, resumes: list[str]):
    cancelled, _ = handed(tracker, host, "attached")
    live, _ = handed(tracker, host, "attached")
    # A round read both hand-offs with their terminals gone, and the user's Cancel of one came before it acted.
    stale = read(tracker)
    assert act.step(tracker.project, "cancel", cancelled).done
    worktrees = dict(host.worktrees)

    with finished():
        look(tracker, stale)
    # A look that reads the task cancelled starts nothing either.
    with finished():
        look(tracker)

    # Only the task still live was resumed, and the worktree the Cancel removed was not brought back.
    assert resumes == [TEXT] and [agent["bead"] for agent in host.agents.values()] == [live]
    assert host.worktrees == worktrees and shown(tracker.project, cancelled) == "cancelled"


def test_a_task_taken_since_the_look_is_not_marked(tracker: Tracker, host: Host, writes: list[list[str]]):
    taken, taken_worktree = handed(tracker, host)
    copied, copied_worktree = handed(tracker, host)
    # A round read both hand-offs as copied, and a session took one through av tb before the round acted.
    stale = read(tracker)
    tracker.bd.beads[taken]["metadata"]["av_terminal"] = "taken"
    host.users = {taken_worktree: [("claude", 5150)], copied_worktree: [TUI]}
    writes.clear()

    with finished():
        look(tracker, stale)

    # The taking session's process is no terminal the command started: its marker stays, and it is not watched.
    assert writes == [["bd", "update", copied, "--set-metadata", "av_terminal=attached"]]
    assert meta(tracker, taken)["av_terminal"] == "taken"


def test_a_marker_bd_will_not_forget_starts_nothing_and_the_next_look_tries_again(
        tracker: Tracker, host: Host, resumes: list[str], monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    run = runs._run
    forgets: list[list[str]] = []

    def locked_once(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if "--unset-metadata" in argv:
            forgets.append(argv)
            if len(forgets) == 1:
                return 1, "database is locked"
        return run(cwd, argv, timeout)

    # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, printed): its bd calls.
    monkeypatch.setattr(runs, "_run", locked_once)

    with finished():
        look(tracker)

    # The hand-off stays on record, so no agent may write its conversation yet.
    assert len(forgets) == 1 and resumes == [] and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "attached"
    # bd answers again: the next look forgets it and continues the conversation.
    with finished():
        look(tracker)
    assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead) and host.agent(bead)["resumed"]


def test_a_task_the_board_runs_is_not_taken_for_one_a_terminal_has(tracker: Tracker, host: Host, writes: list[list[str]]):
    handed_off, its_worktree = handed(tracker, host)
    # A marker a Resume could not forget stays on a task the board runs again: its own agent works in the worktree.
    running = tracker.bd.create("another task")
    assert act.step(tracker.project, "start", running).done
    tracker.bd.beads[running]["metadata"]["av_terminal"] = "copied"
    host.users = {its_worktree: [TUI], str(tracker.project / ".worktrees" / running): [("codex", 5150)]}
    writes.clear()

    with finished():
        look(tracker)

    # Only the task the board holds no agent of is watched: a process in the other's worktree is the board's own.
    assert writes == [["bd", "update", handed_off, "--set-metadata", "av_terminal=attached"]]
    assert meta(tracker, running)["av_terminal"] == "copied" and len(host.agents) == 1


def test_a_task_in_review_is_taken_back_the_same_way(tracker: Tracker, host: Host, resumes: list[str]):
    bead, _ = handed(tracker, host, "attached")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})
    assert label(tracker, bead) == "In review"

    with finished():
        look(tracker)

    assert resumes == [TEXT] and host.agent(bead)["resumed"] and "av_terminal" not in meta(tracker, bead)
    assert shown(tracker.project, bead) == "in_review"
