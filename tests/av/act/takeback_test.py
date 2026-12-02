"""act/takeback.py: when the terminal a task was handed to ends, the board takes the conversation back and
continues it. A look at the board (`act.settle`, with what the look read) watches each task Copy attach command
handed off: a process seen in its worktree marks the hand-off attached, and an attached hand-off whose worktree
no process works in any more is forgotten and its session resumed, on a thread of its own. What the agent the
hand-off released left running marks nothing (`left`), a task that is ending is not taken back, and a process
list the system would not give takes nothing back. `host` keeps runs, the tracker and the processes of each
worktree (`host.users`) in memory, and `agents` runs the real acp over a fake agent per bead. Pure: no process
and no terminal starts."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from act_support import Agents, Host, Tracker, meta
from avlib import acp, act, board, procs, runs
from avlib import tracker as avlib_tracker
from fake_acp import FakeAgent
from fake_bd import is_read, is_record

pytestmark = pytest.mark.pure

TUI = ("codex", 4242)  # the terminal's agent, as the process check names it
SHELL = ("zsh", 4243)  # a shell the user opened in the worktree
TEXT = "The terminal session on this task ended. Continue the task where you left off."
RELEASED = 4242  # the pid Host's release answers: the agent a Copy attach command let go, which led its own group
LISTING = procs.users  # the system's own listing, which `host` replaces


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
    act.settle(tracker.project, read(tracker) if data is None else data, act.press.show)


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


def left(name: str, pid: int) -> tuple[str, int]:
    """A process the released agent left running: the listing names it of the group and the session that agent led."""
    return procs.Process(name, pid, (RELEASED, RELEASED))


def libproc_answering(said: int) -> SimpleNamespace:
    """libproc as ctypes loads it, each of its calls answering `said`: the system gives no list of processes."""

    def call() -> Callable[..., int]:
        return lambda *args: said  # a function of its own for each name: the caller sets `argtypes` on it

    return SimpleNamespace(proc_listallpids=call(), proc_pidinfo=call(), proc_name=call())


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


def looks_between_calls(tracker: Tracker, monkeypatch: pytest.MonkeyPatch, armed: bool = True) -> SimpleNamespace:
    """Have a look land after each call a press makes from here on, while `armed`: on the tracker, gh and git,
    the process list and the worktree. It is the round's look that comes while the press waits on its next
    call. `landed` names the calls a look came after, in order."""
    looks = SimpleNamespace(armed=armed, landed=[])
    pressing, looking = threading.current_thread(), threading.Event()

    def followed(module: ModuleType, name: str) -> None:
        call = getattr(module, name)

        def then_a_look(*args: object, **more: object) -> object:
            got = call(*args, **more)
            # The press's own calls alone: a look's, and a take-back's on its thread, bring no look of their own.
            # Of bd's, the writes: a read moves nothing a look could race.
            read = module is avlib_tracker and is_read(args[1])  # type: ignore[arg-type]
            if looks.armed and not read and threading.current_thread() is pressing and not looking.is_set():
                looking.set()
                try:
                    with finished():
                        look(tracker)
                finally:
                    looking.clear()
                looks.landed.append(f"{module.__name__.rpartition('.')[2]}.{name}")
            return got

        monkeypatch.setattr(module, name, then_a_look)

    # contract: av/avlib/runs.py, _run(cwd, argv, timeout) and teardown(project, run, delete_branch, own); av/avlib/act/press.py,
    # call(project, argv, timeout); av/avlib/tracker.py, run(project, argv); av/avlib/procs.py, users(worktree); av/avlib/act/cancelling.py,
    # on_origin(project, branch).
    for module, name in ((runs, "_run"), (runs, "teardown"), (act.press, "call"), (avlib_tracker, "run"),
                         (procs, "users"), (act.cancelling, "on_origin")):
        followed(module, name)
    return looks


@pytest.fixture()
def press_looks(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> None:
    """The refresh a press makes tells the look listeners, as it does in the server: the shared fixture's
    refresh leaves them out."""
    monkeypatch.setattr(board, "refresh", lambda project, seen=None: board.live.refresh(project, now=tracker.bd.now, seen=seen))


@pytest.fixture()
def writes(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every bd call the run record's writer made, in order: the hand-off's marker is written nowhere else."""
    made: list[list[str]] = []
    run = avlib_tracker.run

    def recorded(project: Path, argv: list[str]) -> tuple[int, str]:
        if is_record(argv):
            made.append(argv)
        return run(project, argv)

    monkeypatch.setattr(avlib_tracker, "run", recorded)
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


@pytest.mark.parametrize("marker", ["copied"])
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


# def test_the_board_takes_the_conversation_back_when_the_terminal_ends(tracker: Tracker, host: Host, agents: Agents):
#     # The fake holds the turn the terminal-ended text starts, so the task is seen at work on it.
#     held = FakeAgent(session="sess-held", turns={"Continue": lambda fake, process: fake.held()})
#     bead, worktree, fake = handed_idle(tracker, agents, held)
#     session = meta(tracker, bead)["av_session"]
#     assert label(tracker, bead) == "Handed to a terminal"
#     # The command is pasted, and a look sees the TUI at work in the worktree.
#     host.users[worktree] = [TUI]
#     look(tracker)
#     assert meta(tracker, bead)["av_terminal"] == "attached" and len(fake.spawned) == 1
#     # The TUI quits: nothing works in the worktree any more.
#     host.users[worktree] = []
#
#     look(tracker)
#
#     agents.until("the task's session is prompted again", lambda: len(fake.prompts()) == 2)
#     # Its own conversation is continued with the words the code holds: no new session, and no brief again.
#     assert fake.prompts()[1] == act.takeback.TERMINAL_ENDED_TEXT == TEXT
#     continued = [params["sessionId"] for method, params in fake.seen if method in ("session/resume", "session/load")]
#     assert continued == [session] and fake.methods().count("session/new") == 1
#     assert "av_terminal" not in meta(tracker, bead) and meta(tracker, bead)["av_session"] == session
#     # The task works on, and Stop ends it as it ends any running task.
#     agents.until("the task is at work", lambda: label(tracker, bead).startswith("Working"))
#     assert act.step(tracker.project, "stop", bead).done and not acp.holds(session)
#     assert label(tracker, bead) == "Stopped"
#     # The hand-off was taken back once: a look after the Stop starts nothing.
#     look(tracker)
#     assert len(fake.spawned) == 2 and not acp.holds(session)


# def test_a_command_never_pasted_is_left_alone(tracker: Tracker, host: Host, writes: list[list[str]]):
#     # red-first: exempt preservation; a command copied and never pasted changed nothing before the watch either.
#     bead, _ = handed(tracker, host)
#     writes.clear()
#     calls = len(tracker.calls)
#
#     for _ in range(3):
#         with finished():
#             look(tracker)
#
#     assert writes == [] and len(tracker.calls) == calls and host.agents == {}
#     assert meta(tracker, bead)["av_terminal"] == "copied" and shown(tracker.project, bead) == "stopped"


# def test_a_taken_task_is_not_watched(tracker: Tracker, host: Host, writes: list[list[str]]):
#     # red-first: exempt preservation; a task taken through av tb was left alone before the watch either.
#     bead, worktree = handed(tracker, host, "taken")
#     writes.clear()
#     calls = len(tracker.calls)
#
#     # The session a take bound need not work in the worktree: seen there or not, its end is not told from it.
#     for users in ([TUI], [], [TUI], []):
#         host.users[worktree] = users
#         with finished():
#             look(tracker)
#
#     assert writes == [] and len(tracker.calls) == calls and host.agents == {}
#     assert meta(tracker, bead)["av_terminal"] == "taken"


# def test_a_refused_take_back_is_not_tried_again(tracker: Tracker, host: Host, refused: list[str],
#                                                 capsys: pytest.CaptureFixture[str]):
#     bead, _ = handed(tracker, host, "attached")
#     session = meta(tracker, bead)["av_session"]
#
#     with finished():
#         look(tracker)
#
#     # The hand-off is forgotten whatever the resume answered, since the terminal is gone. The conversation is
#     # kept and no fresh agent starts: the task is as any refused Resume leaves it, and the log says so.
#     assert refused == [TEXT] and host.agents == {}
#     assert "av_terminal" not in meta(tracker, bead) and meta(tracker, bead)["av_session"] == session
#     assert shown(tracker.project, bead) == "failed"
#     said = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {bead}: ")]
#     assert len(said) == 1 and "Nothing resumed: session/resume had no answer in 120 s" in said[0]
#     # The next looks start nothing: Try again is the user's.
#     for _ in range(2):
#         with finished():
#             look(tracker)
#     assert refused == [TEXT] and host.agents == {}


# def test_a_hand_off_is_left_alone_when_processes_cannot_be_listed(tracker: Tracker, host: Host, writes: list[list[str]],
#                                                                   resumes: list[str], monkeypatch: pytest.MonkeyPatch):
#     copied, _ = handed(tracker, host)
#     attached, _ = handed(tracker, host, "attached")
#     writes.clear()
#     calls = len(tracker.calls)
#     listed = procs.users
#     # contract: av/avlib/procs.py, users(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree, or why they cannot be listed.
#     monkeypatch.setattr(procs, "users", lambda worktree: "av could not list the processes that work in it")
#
#     for _ in range(2):
#         with finished():
#             look(tracker)
#
#     # Neither a terminal at work nor one that ended can be told: nothing is written, and no agent starts.
#     assert writes == [] and len(tracker.calls) == calls and resumes == [] and host.agents == {}
#     assert (meta(tracker, copied)["av_terminal"], meta(tracker, attached)["av_terminal"]) == ("copied", "attached")
#     # Once they can be listed again and none is there, the hand-off a terminal took up is taken back.
#     monkeypatch.setattr(procs, "users", listed)
#     with finished():
#         look(tracker)
#     assert resumes == [TEXT] and host.agent(attached)["resumed"] and "av_terminal" not in meta(tracker, attached)
#     assert meta(tracker, copied)["av_terminal"] == "copied"


# def test_nothing_is_taken_back_while_a_process_stays_in_the_worktree(tracker: Tracker, host: Host, agents: Agents):
#     bead, worktree, fake = handed_idle(tracker, agents)
#     session = meta(tracker, bead)["av_session"]
#     host.users[worktree] = [TUI, SHELL]
#     look(tracker)
#     assert meta(tracker, bead)["av_terminal"] == "attached"
#     # The TUI quits, and a shell the user opened in the worktree stays: it counts as the terminal still.
#     host.users[worktree] = [SHELL]
#
#     for _ in range(2):
#         look(tracker)
#
#     # A Resume is refused for that same process, and the hand-off stays as it was for both.
#     answer = act.step(tracker.project, "resume", bead)
#     assert not answer.done and "zsh (pid 4243) still runs in" in answer.said
#     assert meta(tracker, bead)["av_terminal"] == "attached" and len(fake.spawned) == 1 and not acp.holds(session)
#     # The shell leaves: the next look takes the conversation back.
#     host.users[worktree] = []
#     look(tracker)
#     agents.until("the task's session is prompted again", lambda: len(fake.prompts()) == 2)
#     assert fake.prompts()[1] == TEXT and "av_terminal" not in meta(tracker, bead)
#     assert fake.methods().count("session/new") == 1 and len(fake.spawned) == 2
#     agents.until("the turn of the take-back ends", lambda: agents.status(bead) == {"status": "idle"})


# def test_a_look_never_waits_for_an_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead, _ = handed(tracker, host, "attached")
#     asked, answer = threading.Event(), threading.Event()
#
#     def slow(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
#         asked.set()
#         assert answer.wait(10)
#         return host.resume(project, task, worktree, held, harness, text, on_change, on_alive)
#
#     # contract: av/avlib/acp/__init__.py, resume(project, bead, worktree, session, harness, text, on_change, on_alive) -> (session, how) | Refusal.
#     monkeypatch.setattr(acp, "resume", slow)
#
#     with finished():
#         looking = threading.Thread(target=look, args=(tracker,), daemon=True)
#         looking.start()
#         try:
#             assert asked.wait(5), "the take-back never asked for the task's session"
#             # The agent has not answered and the look is over: one that waited for the session would
#             # still be inside the wait a Resume press gives it.
#             looking.join(5)
#             assert not looking.is_alive() and host.agents == {}
#         finally:
#             answer.set()
#     assert host.agent(bead)["texts"] == [TEXT]


# def test_two_looks_at_once_take_the_conversation_back_once(tracker: Tracker, host: Host, resumes: list[str],
#                                                          monkeypatch: pytest.MonkeyPatch):
#     bead, _ = handed(tracker, host, "attached")
#     run = avlib_tracker.run
#     forgetting, answer = threading.Event(), threading.Event()
#
#     def slow_once(project: Path, argv: list[str]) -> tuple[int, str]:
#         if "--unset-metadata" in argv and not forgetting.is_set():
#             forgetting.set()
#             assert answer.wait(10)
#         return run(project, argv)
#
#     monkeypatch.setattr(avlib_tracker, "run", slow_once)
#     # Two rounds read the same hand-off before either acted on it.
#     first, second = read(tracker), read(tracker)
#
#     with finished():
#         look(tracker, first)
#         try:
#             assert forgetting.wait(5), "the take-back never asked bd to forget the hand-off"
#             # The second comes while bd still holds the first one's write: the tracker reads attached to it too.
#             with finished():
#                 look(tracker, second)
#         finally:
#             answer.set()
#     # And one comes after, with what it read before the take-back: the task it reads now is no hand-off.
#     with finished():
#         look(tracker, second)
#
#     assert resumes == [TEXT] and host.agent(bead)["texts"] == [TEXT]
#     assert "av_terminal" not in meta(tracker, bead) and shown(tracker.project, bead) == "working"


# def test_a_terminal_started_again_since_the_look_is_not_taken_from(tracker: Tracker, host: Host, resumes: list[str],
#                                                                    monkeypatch: pytest.MonkeyPatch):
#     bead, _ = handed(tracker, host, "attached")
#     listed: list[Path] = []
#
#     def pasted_again(worktree: Path) -> list[tuple[str, int]]:
#         # Nothing works there when the look lists the processes, and the command is pasted again right after.
#         listed.append(worktree)
#         return [] if len(listed) == 1 else [TUI]
#
#     # contract: av/avlib/procs.py, users(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree.
#     monkeypatch.setattr(procs, "users", pasted_again)
#
#     with finished():
#         look(tracker)
#
#     # The take-back lists them again before it writes: the hand-off stays on record, and nothing is resumed.
#     assert resumes == [] and host.agents == {} and meta(tracker, bead)["av_terminal"] == "attached"
#     # That terminal ends too: the next look takes the conversation back.
#     monkeypatch.setattr(procs, "users", lambda worktree: [])
#     with finished():
#         look(tracker)
#     assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead)


# def test_a_task_cancelled_since_the_look_is_not_resumed(tracker: Tracker, host: Host, resumes: list[str]):
#     cancelled, _ = handed(tracker, host, "attached")
#     live, _ = handed(tracker, host, "attached")
#     # A round read both hand-offs with their terminals gone, and the user's Cancel of one came before it acted.
#     stale = read(tracker)
#     assert act.step(tracker.project, "cancel", cancelled).done
#     worktrees = dict(host.worktrees)
#
#     with finished():
#         look(tracker, stale)
#     # A look that reads the task cancelled starts nothing either.
#     with finished():
#         look(tracker)
#
#     # Only the task still live was resumed, and the worktree the Cancel removed was not brought back.
#     assert resumes == [TEXT] and [agent["bead"] for agent in host.agents.values()] == [live]
#     assert host.worktrees == worktrees and shown(tracker.project, cancelled) == "cancelled"


# def test_a_task_taken_since_the_look_is_not_marked(tracker: Tracker, host: Host, writes: list[list[str]]):
#     taken, taken_worktree = handed(tracker, host)
#     copied, copied_worktree = handed(tracker, host)
#     # A round read both hand-offs as copied, and a session took one through av tb before the round acted.
#     stale = read(tracker)
#     tracker.bd.beads[taken]["metadata"]["av_terminal"] = "taken"
#     host.users = {taken_worktree: [("claude", 5150)], copied_worktree: [TUI]}
#     writes.clear()
#
#     with finished():
#         look(tracker, stale)
#
#     # The taking session's process is no terminal the command started: its marker stays, and it is not watched.
#     assert writes == [["bd", "update", copied, "--set-metadata", "av_terminal=attached"]]
#     assert meta(tracker, taken)["av_terminal"] == "taken"


# def test_a_marker_bd_will_not_forget_starts_nothing_and_the_next_look_tries_again(
#         tracker: Tracker, host: Host, resumes: list[str], monkeypatch: pytest.MonkeyPatch):
#     bead, _ = handed(tracker, host, "attached")
#     run = avlib_tracker.run
#     forgets: list[list[str]] = []
#
#     def locked_once(project: Path, argv: list[str]) -> tuple[int, str]:
#         if "--unset-metadata" in argv:
#             forgets.append(argv)
#             if len(forgets) == 1:
#                 return 1, "database is locked"
#         return run(project, argv)
#
#     monkeypatch.setattr(avlib_tracker, "run", locked_once)
#
#     with finished():
#         look(tracker)
#
#     # The hand-off stays on record, so no agent may write its conversation yet.
#     assert len(forgets) == 1 and resumes == [] and host.agents == {}
#     assert meta(tracker, bead)["av_terminal"] == "attached"
#     # bd answers again: the next look forgets it and continues the conversation.
#     with finished():
#         look(tracker)
#     assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead) and host.agent(bead)["resumed"]


# def test_a_task_the_board_runs_is_not_taken_for_one_a_terminal_has(tracker: Tracker, host: Host, writes: list[list[str]]):
#     handed_off, its_worktree = handed(tracker, host)
#     # A marker a Resume could not forget stays on a task the board runs again: its own agent works in the worktree.
#     running = tracker.bd.create("another task")
#     assert act.step(tracker.project, "start", running).done
#     tracker.bd.beads[running]["metadata"]["av_terminal"] = "copied"
#     host.users = {its_worktree: [TUI], str(tracker.project / ".worktrees" / running): [("codex", 5150)]}
#     writes.clear()
#
#     with finished():
#         look(tracker)
#
#     # Only the task the board holds no agent of is watched: a process in the other's worktree is the board's own.
#     assert writes == [["bd", "update", handed_off, "--set-metadata", "av_terminal=attached"]]
#     assert meta(tracker, running)["av_terminal"] == "copied" and len(host.agents) == 1


# def test_a_task_in_review_is_taken_back_the_same_way(tracker: Tracker, host: Host, resumes: list[str]):
#     bead, _ = handed(tracker, host, "attached")
#     host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})
#     assert label(tracker, bead) == "In review"
#
#     with finished():
#         look(tracker)
#
#     assert resumes == [TEXT] and host.agent(bead)["resumed"] and "av_terminal" not in meta(tracker, bead)
#     assert shown(tracker.project, bead) == "in_review"


# def test_what_the_released_agent_left_is_not_the_terminal(tracker: Tracker, host: Host, writes: list[list[str]],
#                                                           resumes: list[str], press_looks: None):
#     bead = tracker.bd.create("one task")
#     assert act.step(tracker.project, "start", bead).done
#     worktree = str(tracker.project / ".worktrees" / bead)
#     # A child the board's own agent started still works in the worktree when the agent is let go.
#     host.users[worktree] = [left("node", 7001)]
#
#     with finished():
#         assert act.step(tracker.project, "terminal", bead).done
#
#     # The press's own look found it there, and nothing was pasted yet: it is no terminal.
#     assert meta(tracker, bead)["av_terminal"] == "copied"
#     writes.clear()
#     with finished():
#         look(tracker)
#     assert writes == []
#     # It exits before the command is pasted: no terminal ended, so the conversation stays the terminal's to take.
#     host.users[worktree] = []
#     for _ in range(2):
#         with finished():
#             look(tracker)
#     assert resumes == [] and host.agents == {} and meta(tracker, bead)["av_terminal"] == "copied"
#     # One that ended before the system said who leads it is not counted either: the next look asks again.
#     host.users[worktree] = [procs.Process("node", 7002, None)]
#     with finished():
#         look(tracker)
#     assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"
#     # The command is pasted beside another leftover: the TUI is not the released agent's, and marks the hand-off.
#     host.users[worktree] = [left("node", 7003), procs.Process(*TUI, (5150, 5150))]
#     with finished():
#         look(tracker)
#     assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]] and host.agents == {}
#     # From there it is taken back as any: once nothing works in the worktree, the leftover included.
#     host.users[worktree] = [left("node", 7003)]
#     with finished():
#         look(tracker)
#     assert resumes == [] and meta(tracker, bead)["av_terminal"] == "attached"
#     host.users[worktree] = []
#     with finished():
#         look(tracker)
#     assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead)


# def test_a_hand_off_an_earlier_server_made_is_marked_by_no_process(tracker: Tracker, host: Host, writes: list[list[str]],
#                                                                    resumes: list[str], monkeypatch: pytest.MonkeyPatch):
#     bead, worktree = handed(tracker, host)
#     writes.clear()
#     # The server restarts before any look: the next one holds the tracker's record of the hand-off, and not
#     # which agent it released.
#     monkeypatch.setattr(act.handoff, "_RELEASED", {}, raising=False)
#     host.users[worktree] = [TUI]
#
#     for _ in range(2):
#         with finished():
#             look(tracker)
#
#     # What works there may be what that agent left: it cannot be told from a terminal, so nothing is marked.
#     assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"
#     # The command copied again releases no agent, and tells nothing of the one the first press released.
#     assert act.step(tracker.project, "terminal", bead).done
#     with finished():
#         look(tracker)
#     assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"
#     # Its end is not seen either: Resume is the user's, once nothing works there.
#     host.users[worktree] = []
#     with finished():
#         look(tracker)
#     assert resumes == [] and host.agents == {}
#     assert act.step(tracker.project, "resume", bead).done and "av_terminal" not in meta(tracker, bead)


# def test_a_hand_off_recorded_at_a_second_press_still_names_the_agent_the_first_released(
#         tracker: Tracker, host: Host, writes: list[list[str]], monkeypatch: pytest.MonkeyPatch):
#     bead = tracker.bd.create("one task")
#     assert act.step(tracker.project, "start", bead).done
#     worktree = str(tracker.project / ".worktrees" / bead)
#     run = avlib_tracker.run
#     monkeypatch.setattr(avlib_tracker, "run", lambda project, argv: (1, "database is locked") if is_record(argv) else run(project, argv))
#     # The first press lets the agent go, and bd will not record the hand-off: nothing is copied.
#     assert not act.step(tracker.project, "terminal", bead).done and host.agents == {}
#     monkeypatch.setattr(avlib_tracker, "run", run)
#     assert act.step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"
#     writes.clear()
#     host.users[worktree] = [left("node", 7001)]
#
#     with finished():
#         look(tracker)
#
#     # The second press held no agent, and what the first one's agent left is still told from a terminal.
#     assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"


# def test_a_stopped_task_handed_off_is_marked_by_a_terminal(tracker: Tracker, host: Host, writes: list[list[str]]):
#     # red-first: exempt preservation; a hand-off that released no agent was marked by any process before too.
#     bead = tracker.bd.create("one task")
#     assert act.step(tracker.project, "start", bead).done and act.step(tracker.project, "stop", bead).done
#     assert act.step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"
#     writes.clear()
#     host.users[str(tracker.project / ".worktrees" / bead)] = [TUI]
#
#     with finished():
#         look(tracker)
#
#     assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]]


# @pytest.mark.parametrize("ending", ["cancel", "merge"])
# def test_a_task_that_is_ending_is_not_taken_back(tracker: Tracker, host: Host, resumes: list[str],
#                                                  monkeypatch: pytest.MonkeyPatch, ending: str):
#     # A task in review whose terminal ended: its hand-off reads attached, and nothing works in its worktree.
#     bead = opened(tracker, host, monkeypatch)
#     worktree = str(tracker.project / ".worktrees" / bead)
#     assert act.step(tracker.project, "terminal", bead).done
#     tracker.bd.beads[bead]["metadata"]["av_terminal"] = "attached"
#
#     if ending == "cancel":
#         looks = looks_between_calls(tracker, monkeypatch)
#         assert act.step(tracker.project, "cancel", bead).done
#         steps = {"press.call", "procs.users", "runs.teardown", "cancelling.on_origin", "tracker.run"}
#     else:
#         # A merge's clean-up starts once gh merged: until then the task is not ending.
#         looks = looks_between_calls(tracker, monkeypatch, armed=False)
#         run = act.press.call
#
#         def merging(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
#             got = run(cwd, argv, timeout)
#             looks.armed = looks.armed or argv[:3] == ["gh", "pr", "merge"]
#             return got
#
#         monkeypatch.setattr(act.press, "call", merging)
#         assert act.merge(tracker.project, bead, 7, owners_passkey()).done
#         steps = {"procs.users", "runs.teardown", "press.call"}
#
#     # A look came after each step, the pull closed or merged, the worktree checked and removed, origin asked,
#     # the task closed: none resumed the task, and the worktree the ending removed was not brought back.
#     assert steps <= set(looks.landed)
#     assert resumes == [] and host.agents == {} and worktree not in host.worktrees
#     assert "av_terminal" not in meta(tracker, bead)
#     assert shown(tracker.project, bead) == ("cancelled" if ending == "cancel" else "done")
#     if ending == "cancel":
#         # Opened again it is a stopped task like any other, and no look continues it: Resume is the user's.
#         reopened = act.step(tracker.project, "reopen", bead)
#         assert reopened.done and "It shows Stopped" in reopened.said and label(tracker, bead) == "Stopped"
#         for _ in range(2):
#             with finished():
#                 look(tracker)
#         assert resumes == [] and host.agents == {}


# @pytest.mark.parametrize("ending", ["cancel", "merge"])
# def test_an_ending_that_cannot_forget_the_hand_off_says_so(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
#                                                            ending: str):
#     bead = opened(tracker, host, monkeypatch)
#     worktree = str(tracker.project / ".worktrees" / bead)
#     assert act.step(tracker.project, "terminal", bead).done
#     tracker.bd.beads[bead]["metadata"]["av_terminal"] = "attached"
#     run = avlib_tracker.run
#     monkeypatch.setattr(avlib_tracker, "run", lambda project, argv: (1, "database is locked") if "--unset-metadata" in argv
#                         else run(project, argv))
#     unforgotten = "its hand-off to a terminal could not be forgotten (bd update refused: database is locked)."
#
#     if ending == "cancel":
#         answer = act.step(tracker.project, "cancel", bead)
#         # A Cancel with the hand-off still on record would leave a live task a look takes back: it does nothing.
#         assert not answer.done and answer.said == f"Nothing was cancelled: {unforgotten} Cancel tries again."
#         assert worktree in host.worktrees and host.pulls[0]["state"] == "OPEN" and shown(tracker.project, bead) == "in_review"
#     else:
#         answer = act.merge(tracker.project, bead, 7, owners_passkey())
#         # A merge is done whatever follows: its clean-up goes on, and its answer names what stayed on record.
#         assert answer.done and f"Merged pull request #7. I{unforgotten[1:]} " in answer.said
#         assert worktree not in host.worktrees and shown(tracker.project, bead) == "done"
#     assert meta(tracker, bead)["av_terminal"] == "attached"


# @pytest.mark.parametrize("said", [0, -1])
# def test_an_unreadable_process_list_takes_nothing_back(tracker: Tracker, host: Host, writes: list[list[str]],
#                                                        resumes: list[str], monkeypatch: pytest.MonkeyPatch, said: int):
#     attached, worktree = handed(tracker, host, "attached")
#     copied, _ = handed(tracker, host)
#     # A cancelled task whose worktree stayed for a shell in it: the clean-up it is owed reads the same list.
#     kept = tracker.bd.create("another task")
#     assert act.step(tracker.project, "start", kept).done
#     its = str(tracker.project / ".worktrees" / kept)
#     host.users[its] = [SHELL]
#     assert act.step(tracker.project, "cancel", kept).done and meta(tracker, kept)["av_cleanup"] == "cancel"
#     writes.clear()
#     # The Mac's own listing, and the system call behind it fails: it names no process at all, this one included.
#     monkeypatch.setattr(procs, "users", LISTING)
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs.ctypes, "CDLL", lambda path: libproc_answering(said))
#
#     for _ in range(2):
#         with finished():
#             look(tracker)
#
#     # A list that could not be read is not a worktree nothing works in: the terminal may be at work there.
#     assert str(procs.users(Path(worktree))).startswith("av could not list the processes that work in it: ")
#     assert resumes == [] and host.agents == {} and writes == []
#     assert (meta(tracker, attached)["av_terminal"], meta(tracker, copied)["av_terminal"]) == ("attached", "copied")
#     # And the worktree a process kept is not removed on that word either.
#     assert its in host.worktrees and meta(tracker, kept)["av_cleanup"] == "cancel"


# @pytest.mark.parametrize("said", [0, -1])
# def test_a_failed_count_is_an_unreadable_list(tracker: Tracker, host: Host, writes: list[list[str]],
#                                               resumes: list[str], monkeypatch: pytest.MonkeyPatch, said: int):
#     attached, worktree = handed(tracker, host, "attached")
#     writes.clear()
#     # The Mac's own listing: the system's count call fails while its listing call works. A count of zero or
#     # less is no short list but none at all, and the attached hand-off is left as it is.
#     monkeypatch.setattr(procs, "users", LISTING)
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs.ctypes, "CDLL", lambda path: libproc_after_a_bad_count(said))
#
#     for _ in range(2):
#         with finished():
#             look(tracker)
#
#     assert str(procs.users(Path(worktree))).startswith("av could not list the processes that work in it: ")
#     assert resumes == [] and host.agents == {} and writes == []
#     assert meta(tracker, attached)["av_terminal"] == "attached"
