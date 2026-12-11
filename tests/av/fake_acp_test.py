"""What a test hands the fake agent (fake_acp.py): the script of a turn and the answer to a request, each
as the client (avlib.acp) sees it. Pure: no process starts."""

import threading
import time

import pytest
from avlib.acp import client, harnesses, supervisor
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure
SOON = 5.0


def until(what, held, within=SOON):
    end = time.monotonic() + within
    while not held():
        assert time.monotonic() < end, f"not within {within:g} s: {what}"
        time.sleep(0.005)


@pytest.fixture()
def scripted(monkeypatch):
    """Makes the fake agent every start or resume spawns; whatever a test leaves running is ended after it."""

    def make(**given):
        fake = FakeAgent(**given)
        monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
        return fake

    yield make
    supervisor.end_all(0.5)


@pytest.fixture()
def task(tmp_path, monkeypatch):
    """A task with a worktree, in a process that is the av server: statuses are this process's own."""
    monkeypatch.setattr(supervisor, "_HOST", True)
    # A row with no mode, model or trust: the fake agent speaks the protocol.
    monkeypatch.setitem(harnesses.HARNESSES, "plain", harnesses.Harness("plain", "plain"))
    worktree = tmp_path / "repo" / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    return {"project": tmp_path / "repo", "bead": "p-1", "worktree": worktree}


def start(task, brief, trust=False, on_change=None, on_alive=None):
    spec = client.AgentSpec(task["project"], task["bead"], task["worktree"], "plain", client.Callbacks(on_change, on_alive))
    return supervisor.start(spec, brief, trust)


def resume(task):
    return supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], "plain"), "sess-1")


def status(task):
    return supervisor.statuses(task["project"]).get(task["bead"])


def test_a_turn_script_runs_the_turn_of_its_word(scripted, task):
    ran = []

    def quiet(fake, process):
        ran.append((fake, process))
        return "refusal"

    fake = scripted(turns={"QUIET": quiet})

    start(task, "Stay QUIET and WAIT")  # QUIET is the first marker word, so WAIT's turn does not run

    until("the turn ends", lambda: (status(task) or {}).get("status") == "failed")
    assert status(task) == {"status": "failed", "cause": "the agent refused to continue"}
    assert ran == [(fake, fake.process)]


def test_a_script_ends_its_turn_as_a_built_in_turn_does(scripted, task):
    returned = threading.Event()

    def silent(fake, process):
        returned.set()
        return None

    scripted(turns={"BROKE": lambda fake, process: {"code": -32603, "message": "out of credit"}, "SILENT": silent})

    session = start(task, "BROKE now")
    until("the turn fails", lambda: (status(task) or {}).get("status") == "failed")
    assert status(task) == {"status": "failed", "cause": "out of credit"}

    supervisor.send(session, "SILENT now")
    assert returned.wait(SOON)
    time.sleep(0.05)
    # The process still runs, so any answer to the prompt would have ended the turn: it is still open.
    assert status(task) == {"status": "working"} and supervisor.in_flight() == 1



def test_a_script_wins_over_the_built_in_turn_of_its_word(scripted, task):
    ran, shown = [], []

    def brief(fake, process):
        ran.append("script")
        return "end_turn"

    scripted(turns={"WAIT": brief})

    session = start(task, "WAIT on the tests", on_change=lambda bead: shown.append(status(task)))

    # The built-in WAIT reports a tool call and holds its turn until release(): this one said nothing and ended.
    until("the scripted turn ends", lambda: shown[-1:] == [{"status": "idle"}])
    assert ran == ["script"] and shown == [{"status": "working"}, {"status": "idle"}]

    supervisor.send(session, "carry on")
    until("the plain turn ends", lambda: len(shown) >= 5)
    assert shown[2:] == [{"status": "working"}, {"status": "working", "detail": "Read the brief"}, {"status": "idle"}]
    assert ran == ["script"]



def test_a_script_sends_updates_and_waits_through_public_methods(scripted, task):
    ended = []

    def look(fake, process):
        fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "s1", "title": "Look around"})
        ended.append(fake.held())
        return ended[-1]

    fake = scripted(turns={"LOOK": look})

    session = start(task, "LOOK once")
    until("the script's update shows", lambda: status(task) == {"status": "working", "detail": "Look around"})
    fake.release()
    until("the turn ends", lambda: status(task) == {"status": "idle"})

    supervisor.send(session, "LOOK again")
    until("the second turn waits", lambda: status(task) == {"status": "working", "detail": "Look around"})
    assert supervisor.stop(session) is None  # sends session/cancel and waits for the turn to end

    assert ended == ["end_turn", "cancelled"]



def test_a_request_answer_takes_its_method(scripted, task):
    def gone(fake, process, rid, params):
        process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": "Session not found"}})
        return True

    fake = scripted(answers={"session/resume": gone})

    said = resume(task)

    assert said == supervisor.Refusal("Session not found")
    assert status(task) == {"status": "failed", "cause": "Session not found"}
    assert fake.methods() == ["initialize", "session/resume"]  # initialize, with no entry, was answered as ever



def test_an_answer_may_leave_a_request_or_hand_it_back(scripted, task):
    left, got = [], []
    asked = threading.Event()

    def leave(fake, process, rid, params):
        left.append((process, rid))
        asked.set()
        return True

    scripted(answers={"session/resume": leave})
    resuming = threading.Thread(target=lambda: got.append(resume(task)))
    resuming.start()
    assert asked.wait(SOON)
    resuming.join(0.05)
    assert got == []  # the fake said nothing more, so the client still waits for its answer

    process, rid = left[0]
    process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": "Answered late"}})
    resuming.join(SOON)
    assert got == [supervisor.Refusal("Answered late")]

    passed = []

    def hand_back(fake, process, rid, params):
        passed.append((fake, process, params))
        return False

    fake = scripted(answers={"session/resume": hand_back})

    assert resume(task) == ("sess-1", "resume")  # what the fake answers with no entry
    assert passed == [(fake, fake.process, {"sessionId": "sess-1", "cwd": str(task["worktree"]), "mcpServers": []})]

