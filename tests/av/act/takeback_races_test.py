"""Take-back racing a look or an ending: a task taken, cancelled or ending since the look began
is not resumed or marked, and an ending that cannot forget the hand-off says so. The hand-off
marking itself is in takeback_test.py. Pure: no process starts."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from act_support import URL, Host, Tracker, meta, opened, owners_passkey, shown
from avlib import procs, runs
from avlib import tracker as avlib_tracker
from avlib.acp import supervisor
from avlib.act import cancelling, handoff, hooks, landing, press
from avlib.act.landing import step
from avlib.board import inputs, live, state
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
    got = inputs.collect(tracker.project, now=tracker.bd.now)
    assert got is not None
    return got[1]


def label(tracker: Tracker, bead: str) -> str:
    """What the task's chip says of the tracker and the agents as they are now, whatever page is written."""
    data = read(tracker)
    issue = next(i for i in data["issues"] if i["id"] == bead)
    return state.label(issue, data, state.task_state(issue, data))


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


def left(name: str, pid: int) -> tuple[str, int]:
    """A process the released agent left running: the listing names it of the group and the session that agent led."""
    return procs.Process(name, pid, (RELEASED, RELEASED))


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
    for module, name in ((runs, "_run"), (runs, "teardown"), (press, "call"), (avlib_tracker, "run"),
                         (procs, "users"), (cancelling, "on_origin")):
        followed(module, name)
    return looks


@pytest.fixture()
def press_looks(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> None:
    """The refresh a press makes tells the look listeners, as it does in the server: the shared fixture's
    refresh leaves them out."""
    refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    monkeypatch.setattr(live, "refresh", lambda project, seen=None: refresh(project, now=tracker.bd.now, seen=seen))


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

    def counted(spec, held, text=""):
        asked.append(text)
        return host.resume(spec, held, text)

    # contract: av/avlib/acp/supervisor.py, resume(spec, session, text) -> (session, how) | Refusal.
    monkeypatch.setattr(supervisor, "resume", counted)
    return asked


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


def test_a_marker_bd_will_not_forget_after_the_resume_says_so_and_leaves_it(
        tracker: Tracker, host: Host, resumes: list[str], monkeypatch: pytest.MonkeyPatch):
    bead, _ = handed(tracker, host, "attached")
    run = avlib_tracker.run
    forgets: list[list[str]] = []

    def locked_once(project: Path, argv: list[str]) -> tuple[int, str]:
        if "--unset-metadata" in argv:
            forgets.append(argv)
            if len(forgets) == 1:
                return 1, "database is locked"
        return run(project, argv)

    monkeypatch.setattr(avlib_tracker, "run", locked_once)

    with finished():
        look(tracker)

    # The conversation was continued first, and the hand-off stays on record: bd refused to forget it.
    assert len(forgets) == 1 and resumes == [TEXT] and host.agent(bead)["resumed"]
    assert meta(tracker, bead)["av_terminal"] == "attached"
    # Its agent holds the task now, so the next look starts nothing: a Resume forgets the marker once it runs.
    with finished():
        look(tracker)
    assert len(forgets) == 1 and resumes == [TEXT]


def test_a_task_the_board_runs_is_not_taken_for_one_a_terminal_has(tracker: Tracker, host: Host, writes: list[list[str]]):
    handed_off, its_worktree = handed(tracker, host)
    # A marker a Resume could not forget stays on a task the board runs again: its own agent works in the worktree.
    running = tracker.bd.create("another task")
    assert step(tracker.project, "start", running).done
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


def test_what_the_released_agent_left_is_not_the_terminal(tracker: Tracker, host: Host, writes: list[list[str]],
                                                          resumes: list[str], press_looks: None):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    # A child the board's own agent started still works in the worktree when the agent is let go.
    host.users[worktree] = [left("node", 7001)]

    with finished():
        assert step(tracker.project, "terminal", bead).done

    # The press's own look found it there, and nothing was pasted yet: it is no terminal.
    assert meta(tracker, bead)["av_terminal"] == "copied"
    writes.clear()
    with finished():
        look(tracker)
    assert writes == []
    # It exits before the command is pasted: no terminal ended, so the conversation stays the terminal's to take.
    host.users[worktree] = []
    for _ in range(2):
        with finished():
            look(tracker)
    assert resumes == [] and host.agents == {} and meta(tracker, bead)["av_terminal"] == "copied"
    # One that ended before the system said who leads it is not counted either: the next look asks again.
    host.users[worktree] = [procs.Process("node", 7002, None)]
    with finished():
        look(tracker)
    assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"
    # The command is pasted beside another leftover: the TUI is not the released agent's, and marks the hand-off.
    host.users[worktree] = [left("node", 7003), procs.Process(*TUI, (5150, 5150))]
    with finished():
        look(tracker)
    assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]] and host.agents == {}
    # From there it is taken back as any: once nothing works in the worktree, the leftover included.
    host.users[worktree] = [left("node", 7003)]
    with finished():
        look(tracker)
    assert resumes == [] and meta(tracker, bead)["av_terminal"] == "attached"
    host.users[worktree] = []
    with finished():
        look(tracker)
    assert resumes == [TEXT] and "av_terminal" not in meta(tracker, bead)


def test_a_hand_off_before_a_restart_is_taken_back_from_its_kept_identity(tracker: Tracker, host: Host, writes: list[list[str]],
                                                                   resumes: list[str], monkeypatch: pytest.MonkeyPatch):
    bead, worktree = handed(tracker, host)
    writes.clear()
    # The server restarts before any look: this process knows no released agent, but the bead kept
    # the identity and leaders the hand-off let go.
    monkeypatch.setattr(handoff, "_RELEASED", {}, raising=False)
    assert runs.marks(next(i for i in read(tracker)["issues"] if i["id"] == bead))[runs.HANDOFF_AGENT]
    # What that agent left, and nothing else, marks nothing: its group is the kept leaders'.
    host.users[worktree] = [left("node", 7001)]
    for _ in range(2):
        with finished():
            look(tracker)
    assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"
    # The command copied again releases no agent and overwrites nothing, so the kept identity stands.
    assert step(tracker.project, "terminal", bead).done
    writes.clear()
    # A terminal pasted beside the leftover is told from it by the kept leaders, and marks attached.
    host.users[worktree] = [left("node", 7001), procs.Process(*TUI, (5150, 5150))]
    with finished():
        look(tracker)
    assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]]
    # Its end is seen once nothing works there: resumed exactly once, and the kept identity goes with the marker.
    host.users[worktree] = [left("node", 7001)]
    with finished():
        look(tracker)
    assert resumes == [] and meta(tracker, bead)["av_terminal"] == "attached"
    host.users[worktree] = []
    with finished():
        look(tracker)
    assert resumes == [TEXT] and host.agent(bead)["resumed"]
    kept = meta(tracker, bead)
    assert not any(key in kept for key in runs.HANDOFF_KEYS)


def test_a_recycled_leader_group_is_not_the_released_agents_leftovers(tracker: Tracker, host: Host, writes: list[list[str]],
                                                                   monkeypatch: pytest.MonkeyPatch):
    # The writer's own token: the held agent as the listing names it, started stamp and all, with a
    # stand-in holding() so the release reads that row instead of the pid alone.
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    host.users[worktree] = [procs.Process("codex", RELEASED, (RELEASED, RELEASED), started="then", exe="/opt/codex")]
    monkeypatch.setattr(
        supervisor, "holding",
        lambda session: SimpleNamespace(
            process=SimpleNamespace(pid=RELEASED, args=("/opt/codex",)), state={"status": "idle"}
        ),
    )
    assert step(tracker.project, "terminal", bead).done
    token = runs.marks(next(i for i in read(tracker)["issues"] if i["id"] == bead))[runs.HANDOFF_AGENT]
    assert token.split(":")[1] == "then", "the kept token carries the started stamp"
    writes.clear()
    monkeypatch.setattr(handoff, "_RELEASED", {}, raising=False)
    # A later process recycled the pid (its started stamp differs): its group is not the released
    # agent's leftovers, so what works there counts as a terminal.
    host.users[worktree] = [
        left("node", 7001),
        procs.Process("codex", RELEASED, (RELEASED, RELEASED), started="later", exe="/opt/codex"),
    ]
    with finished():
        look(tracker)
    assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]]


def test_a_hand_off_the_record_refused_is_released_at_the_next_press_and_named(
        tracker: Tracker, host: Host, writes: list[list[str]], monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    run = avlib_tracker.run
    monkeypatch.setattr(avlib_tracker, "run", lambda project, argv: (1, "database is locked") if is_record(argv) else run(project, argv))
    # bd will not record the hand-off, so the agent is not let go and nothing is copied.
    first = step(tracker.project, "terminal", bead)
    assert not first.done and "still held" in first.said and host.agents != {}
    monkeypatch.setattr(avlib_tracker, "run", run)
    assert step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"
    writes.clear()
    host.users[worktree] = [left("node", 7001)]

    with finished():
        look(tracker)

    # The press released the agent, and what it left running is still told from a terminal.
    assert writes == [] and meta(tracker, bead)["av_terminal"] == "copied"


def test_a_stopped_task_handed_off_is_marked_by_a_terminal(tracker: Tracker, host: Host, writes: list[list[str]]):
    # red-first: exempt preservation; a hand-off that released no agent was marked by any process before too.
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done and step(tracker.project, "stop", bead).done
    assert step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"
    writes.clear()
    host.users[str(tracker.project / ".worktrees" / bead)] = [TUI]

    with finished():
        look(tracker)

    assert writes == [["bd", "update", bead, "--set-metadata", "av_terminal=attached"]]


@pytest.mark.parametrize("ending", ["cancel", "merge"])
def test_a_task_that_is_ending_is_not_taken_back(tracker: Tracker, host: Host, resumes: list[str],
                                                 monkeypatch: pytest.MonkeyPatch, ending: str):
    # A task in review whose terminal ended: its hand-off reads attached, and nothing works in its worktree.
    bead = opened(tracker, host, monkeypatch)
    worktree = str(tracker.project / ".worktrees" / bead)
    assert step(tracker.project, "terminal", bead).done
    tracker.bd.beads[bead]["metadata"]["av_terminal"] = "attached"

    if ending == "cancel":
        looks = looks_between_calls(tracker, monkeypatch)
        assert step(tracker.project, "cancel", bead).done
        steps = {"press.call", "procs.users", "runs.teardown", "cancelling.on_origin", "tracker.run"}
    else:
        # A merge's clean-up starts once gh merged: until then the task is not ending.
        looks = looks_between_calls(tracker, monkeypatch, armed=False)
        run = press.call

        def merging(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
            got = run(cwd, argv, timeout)
            looks.armed = looks.armed or argv[:3] == ["gh", "pr", "merge"]
            return got

        monkeypatch.setattr(press, "call", merging)
        managed = landing.submit_merge

        def merging_managed(project: Path, pr: str, *, base: str, head: str, repo: str) -> object:
            merged = managed(project, pr, base=base, head=head, repo=repo)
            looks.armed = True
            return merged

        monkeypatch.setattr(landing, "submit_merge", merging_managed)
        assert landing.merge(tracker.project, bead, 7, owners_passkey()).done
        steps = {"procs.users", "runs.teardown", "press.call"}

    # A look came after each step, the pull closed or merged, the worktree checked and removed, origin asked,
    # the task closed: none resumed the task, and the worktree the ending removed was not brought back.
    assert steps <= set(looks.landed)
    assert resumes == [] and host.agents == {} and worktree not in host.worktrees
    assert "av_terminal" not in meta(tracker, bead)
    assert shown(tracker.project, bead) == ("cancelled" if ending == "cancel" else "done")
    if ending == "cancel":
        # Opened again it is a stopped task like any other, and no look continues it: Resume is the user's.
        reopened = step(tracker.project, "reopen", bead)
        assert reopened.done and "It shows Stopped" in reopened.said and label(tracker, bead) == "Stopped"
        for _ in range(2):
            with finished():
                look(tracker)
        assert resumes == [] and host.agents == {}


@pytest.mark.parametrize("ending", ["cancel", "merge"])
def test_an_ending_that_cannot_forget_the_hand_off_says_so(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
                                                           ending: str):
    bead = opened(tracker, host, monkeypatch)
    worktree = str(tracker.project / ".worktrees" / bead)
    assert step(tracker.project, "terminal", bead).done
    tracker.bd.beads[bead]["metadata"]["av_terminal"] = "attached"
    run = avlib_tracker.run
    monkeypatch.setattr(avlib_tracker, "run", lambda project, argv: (1, "database is locked") if "--unset-metadata" in argv
                        else run(project, argv))
    unforgotten = "its hand-off to a terminal could not be forgotten (bd update refused: database is locked)."

    if ending == "cancel":
        answer = step(tracker.project, "cancel", bead)
        # A Cancel with the hand-off still on record would leave a live task a look takes back: it does nothing.
        assert not answer.done and answer.said == f"Nothing was cancelled: {unforgotten} Cancel tries again."
        assert worktree in host.worktrees and host.pulls[0]["state"] == "OPEN" and shown(tracker.project, bead) == "in_review"
    else:
        answer = landing.merge(tracker.project, bead, 7, owners_passkey())
        # A merge is done whatever follows: its clean-up goes on, and its answer names what stayed on record.
        assert answer.done and f"Merged pull request #7. I{unforgotten[1:]} " in answer.said
        assert worktree not in host.worktrees and shown(tracker.project, bead) == "done"
    assert meta(tracker, bead)["av_terminal"] == "attached"


@pytest.mark.parametrize("said", [0, -1])
def test_an_unreadable_process_list_takes_nothing_back(tracker: Tracker, host: Host, writes: list[list[str]],
                                                       resumes: list[str], monkeypatch: pytest.MonkeyPatch, said: int):
    attached, worktree = handed(tracker, host, "attached")
    copied, _ = handed(tracker, host)
    # A cancelled task whose worktree stayed for a shell in it: the clean-up it is owed reads the same list.
    kept = tracker.bd.create("another task")
    assert step(tracker.project, "start", kept).done
    its = str(tracker.project / ".worktrees" / kept)
    host.users[its] = [SHELL]
    assert step(tracker.project, "cancel", kept).done and meta(tracker, kept)["av_cleanup"] == "cancel"
    writes.clear()
    # The Mac's own listing, and the system call behind it fails: it names no process at all, this one included.
    monkeypatch.setattr(procs, "users", LISTING)
    monkeypatch.setattr(procs.sys, "platform", "darwin")
    monkeypatch.setattr(procs.ctypes, "CDLL", lambda path: libproc_answering(said))

    for _ in range(2):
        with finished():
            look(tracker)

    # A list that could not be read is not a worktree nothing works in: the terminal may be at work there.
    assert str(procs.users(Path(worktree))).startswith("av could not list the processes that work in it: ")
    assert resumes == [] and host.agents == {} and writes == []
    assert (meta(tracker, attached)["av_terminal"], meta(tracker, copied)["av_terminal"]) == ("attached", "copied")
    # And the worktree a process kept is not removed on that word either.
    assert its in host.worktrees and meta(tracker, kept)["av_cleanup"] == "cancel"


@pytest.mark.parametrize("said", [0, -1])
def test_a_failed_count_is_an_unreadable_list(tracker: Tracker, host: Host, writes: list[list[str]],
                                              resumes: list[str], monkeypatch: pytest.MonkeyPatch, said: int):
    attached, worktree = handed(tracker, host, "attached")
    writes.clear()
    # The Mac's own listing: the system's count call fails while its listing call works. A count of zero or
    # less is no short list but none at all, and the attached hand-off is left as it is.
    monkeypatch.setattr(procs, "users", LISTING)
    monkeypatch.setattr(procs.sys, "platform", "darwin")
    monkeypatch.setattr(procs.ctypes, "CDLL", lambda path: libproc_after_a_bad_count(said))

    for _ in range(2):
        with finished():
            look(tracker)

    assert str(procs.users(Path(worktree))).startswith("av could not list the processes that work in it: ")
    assert resumes == [] and host.agents == {} and writes == []
    assert meta(tracker, attached)["av_terminal"] == "attached"
