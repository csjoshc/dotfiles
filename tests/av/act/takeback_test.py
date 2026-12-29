"""Taking a conversation back from a terminal: the hand-off marker, the processes that say a
terminal is there, and a look that never waits for an agent. The ending races - a task ending
while a look runs - are in takeback_races_test.py. Pure: no process starts."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from act_support import Agents, Host, Tracker, meta, shown
from avlib import procs, runs
from avlib import tracker as avlib_tracker
from avlib.acp import supervisor
from avlib.act import hooks, press, takeback
from avlib.act.landing import step
from avlib.board import inputs, state
from fake_acp import FakeAgent
from fake_bd import is_record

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
    got = inputs.collect(tracker.project, now=tracker.bd.now)
    assert got is not None
    return got[1]


def label(tracker: Tracker, bead: str) -> str:
    """What the task's chip says of the tracker and the agents as they are now, whatever page is written."""
    data = read(tracker)
    issue = next(i for i in data["issues"] if i["id"] == bead)
    return state.label(issue, data, state.task_state(issue, data))


def look(tracker: Tracker, data: dict | None = None) -> None:
    """The server looks at the board: what it read (`data`, else what the tracker holds now) is told to the
    look listeners, with the refresh a press asks for."""
    hooks.settle(tracker.project, read(tracker) if data is None else data, press.show)


def _left(before: set[threading.Thread]) -> set[threading.Thread]:
    """The threads started since `before` that still run. The one thread that tells the status listeners
    (act/press.py) starts at the first change and lives on: it is none of a test's."""
    return set(threading.enumerate()) - before - {press.teller()}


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
    assert step(tracker.project, "start", bead).done
    assert step(tracker.project, "terminal", bead).done
    assert meta(tracker, bead)["av_terminal"] == "copied" and host.agents == {}
    tracker.bd.beads[bead]["metadata"]["av_terminal"] = marker
    return bead, str(tracker.project / ".worktrees" / bead)


def handed_idle(tracker: Tracker, agents: Agents, fake: FakeAgent | None = None) -> tuple[str, str, FakeAgent]:
    """The same over the real acp: the task's fake agent ended its brief's turn, then Copy attach command let it
    go. (the bead, its worktree, its fake agent)."""
    bead = tracker.bd.create("one task")
    if fake is not None:
        agents.fakes[bead] = fake
    assert step(tracker.project, "start", bead).done
    agents.until("the brief's turn ends", lambda: agents.status(bead) == {"status": "idle"})
    assert step(tracker.project, "terminal", bead).done
    assert meta(tracker, bead)["av_terminal"] == "copied" and not supervisor.holds(meta(tracker, bead)["av_session"])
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
def refused(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A resume that is refused with the conversation kept, as a session/resume that had no answer leaves it:
    the task failed with the cause, and nothing says the conversation is gone. The text of each resume asked."""
    asked: list[str] = []

    def transient(spec, held, text=""):
        asked.append(text)
        host.failed[spec.bead] = "session/resume had no answer in 120 s"
        return supervisor.Refusal(host.failed[spec.bead])

    # contract: av/avlib/acp/supervisor.py, resume(spec, session, text) -> (session, how) | Refusal.
    monkeypatch.setattr(supervisor, "resume", transient)
    return asked


@pytest.fixture()
def resumes(host: Host, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The text of each resume asked of acp, in order, each answered as the host answers it."""
    asked: list[str] = []

    def counted(spec, held, text=""):
        asked.append(text)
        return host.resume(spec, held, text)

    # contract: av/avlib/acp/supervisor.py, resume(spec, session, text) -> (session, how) | Refusal.
    monkeypatch.setattr(supervisor, "resume", counted)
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
    assert fake.prompts()[1] == takeback.TERMINAL_ENDED_TEXT == TEXT
    continued = [params["sessionId"] for method, params in fake.seen if method in ("session/resume", "session/load")]
    assert continued == [session] and fake.methods().count("session/new") == 1
    assert "av_terminal" not in meta(tracker, bead) and meta(tracker, bead)["av_session"] == session
    # The task works on, and Stop ends it as it ends any running task.
    agents.until("the task is at work", lambda: label(tracker, bead).startswith("Working"))
    assert step(tracker.project, "stop", bead).done and not supervisor.holds(session)
    assert label(tracker, bead) == "Stopped"
    # The hand-off was taken back once: a look after the Stop starts nothing.
    look(tracker)
    assert len(fake.spawned) == 2 and not supervisor.holds(session)


def test_short_terminal_session_taken_back(tracker: Tracker, host: Host, resumes: list[str],
                                           monkeypatch: pytest.MonkeyPatch):
    """A terminal seen once and gone: the take-back settles on the refresh that follows it, and the
    hand-off is forgotten only after the resume succeeded."""
    bead, worktree = handed(tracker, host)
    forgotten: list[bool] = []
    forget = runs.forget

    def remembering(project: Path, bead_id: str, keys: list[str]) -> runs.Refusal | None:
        forgotten.append(any(agent["bead"] == bead_id for agent in host.agents.values()))
        return forget(project, bead_id, keys)

    monkeypatch.setattr(runs, "forget", remembering)
    # The command was pasted for one look, then its TUI quit before the take-back listed again.
    host.users[worktree] = [TUI]
    with finished():
        look(tracker)
    assert meta(tracker, bead)["av_terminal"] == "attached"
    host.users[worktree] = []

    with finished():
        look(tracker)

    # The resume came first (an agent existed when the marker was forgotten), with the code's words.
    assert resumes == [TEXT] and forgotten == [True] and "av_terminal" not in meta(tracker, bead)
    assert host.agent(bead)["resumed"]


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

    # The resume was refused, so the hand-off stays: it is forgotten only after a resume that succeeded.
    # The conversation is kept and no fresh agent starts: the task is as any refused Resume leaves it.
    assert refused == [TEXT] and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "attached" and meta(tracker, bead)["av_session"] == session
    assert shown(tracker.project, bead) == "failed"
    said = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {bead}: ")]
    assert len(said) == 1 and "Nothing resumed: session/resume had no answer in 120 s" in said[0]
    # The next looks start nothing: Try again is the user's.
    for _ in range(2):
        with finished():
            look(tracker)
    assert refused == [TEXT] and host.agents == {}


@pytest.mark.parametrize("success", [False, True])
def test_pending_retry_keeps_handoff_until_bound(tracker, host, refused, monkeypatch, success):
    bead, _ = handed(tracker, host, "attached")
    with finished():
        look(tracker)
    release = threading.Event()
    resume = host.resume if success else supervisor.resume

    def slow(*args):
        assert release.wait(5)
        return resume(*args)

    monkeypatch.setattr(press, "ANSWER_WAIT", 0)
    monkeypatch.setattr(supervisor, "resume", slow)
    with finished():
        try:
            assert step(tracker.project, "try_again", bead).done
            assert meta(tracker, bead)[runs.TERMINAL] == runs.ATTACHED
        finally:
            release.set()
    assert (runs.TERMINAL not in meta(tracker, bead)) == success


def test_try_again_clears_a_failed_take_back_only_after_success(tracker, host, refused, monkeypatch):
    bead, _ = handed(tracker, host, "attached")
    with finished():
        look(tracker)
    assert refused == [TEXT]
    assert not step(tracker.project, "try_again", bead).done
    assert meta(tracker, bead)[runs.TERMINAL] == runs.ATTACHED
    monkeypatch.setattr(supervisor, "resume", host.resume)
    assert step(tracker.project, "try_again", bead).done
    assert runs.TERMINAL not in meta(tracker, bead)
    assert runs.RELEASED not in meta(tracker, bead)


def test_a_hand_off_is_left_alone_when_processes_cannot_be_listed(tracker: Tracker, host: Host, writes: list[list[str]],
                                                                  resumes: list[str], monkeypatch: pytest.MonkeyPatch):
    copied, _ = handed(tracker, host)
    attached, _ = handed(tracker, host, "attached")
    writes.clear()
    calls = len(tracker.calls)
    listed = procs.users
    # contract: av/avlib/procs.py, users(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree, or why they cannot be listed.
    monkeypatch.setattr(procs, "users", lambda worktree: "av could not list the processes that work in it")

    for _ in range(2):
        with finished():
            look(tracker)

    # Neither a terminal at work nor one that ended can be told: nothing is written, and no agent starts.
    assert writes == [] and len(tracker.calls) == calls and resumes == [] and host.agents == {}
    assert (meta(tracker, copied)["av_terminal"], meta(tracker, attached)["av_terminal"]) == ("copied", "attached")
    # Once they can be listed again and none is there, the hand-off a terminal took up is taken back.
    monkeypatch.setattr(procs, "users", listed)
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

    # The automatic take-back waits for the shell to leave, as it did: the hand-off stands.
    assert meta(tracker, bead)["av_terminal"] == "attached" and len(fake.spawned) == 1 and not supervisor.holds(session)
    # A Resume pressed by hand is not refused for that same shell, which writes no session: it takes
    # the conversation back, and the hand-off is forgotten as a resumed task's is.
    answer = step(tracker.project, "resume", bead)
    assert answer.done and "zsh (pid 4243) still runs in" not in answer.said
    assert "av_terminal" not in meta(tracker, bead)


def test_a_look_never_waits_for_an_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    asked, answer = threading.Event(), threading.Event()

    def slow(spec, held, text=""):
        asked.set()
        assert answer.wait(10)
        return host.resume(spec, held, text)

    # contract: av/avlib/acp/supervisor.py, resume(spec, session, text) -> (session, how) | Refusal.
    monkeypatch.setattr(supervisor, "resume", slow)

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
    run = avlib_tracker.run
    forgetting, answer = threading.Event(), threading.Event()

    def slow_once(project: Path, argv: list[str]) -> tuple[int, str]:
        if "--unset-metadata" in argv and not forgetting.is_set():
            forgetting.set()
            assert answer.wait(10)
        return run(project, argv)

    monkeypatch.setattr(avlib_tracker, "run", slow_once)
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

    # contract: av/avlib/procs.py, users(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree.
    monkeypatch.setattr(procs, "users", pasted_again)

    with finished():
        look(tracker)

    # The take-back lists them again before it writes: the hand-off stays on record, and nothing is resumed.
    assert resumes == [] and host.agents == {} and meta(tracker, bead)["av_terminal"] == "attached"
    # That terminal ends too: the next look takes the conversation back.
    monkeypatch.setattr(procs, "users", lambda worktree: [])
    with finished():
        look(tracker)
    assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead)


def test_a_task_cancelled_since_the_look_is_not_resumed(tracker: Tracker, host: Host, resumes: list[str]):
    cancelled, _ = handed(tracker, host, "attached")
    live, _ = handed(tracker, host, "attached")
    # A round read both hand-offs with their terminals gone, and the user's Cancel of one came before it acted.
    stale = read(tracker)
    assert step(tracker.project, "cancel", cancelled).done
    worktrees = dict(host.worktrees)

    with finished():
        look(tracker, stale)
    # A look that reads the task cancelled starts nothing either.
    with finished():
        look(tracker)

    # Only the task still live was resumed, and the worktree the Cancel removed was not brought back.
    assert resumes == [TEXT] and [agent["bead"] for agent in host.agents.values()] == [live]
    assert host.worktrees == worktrees and shown(tracker.project, cancelled) == "cancelled"
