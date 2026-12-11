"""A turn with no word from its agent for too long (acp/client.py's silent watch) against the
in-process fake agent (fake_acp.py): Needs you while it is quiet, and a Reply interrupts it.
Pure: no process starts."""


import queue
import threading
import time
from typing import Any

import pytest
from acp_support import SOON, start, status, until
from avlib.acp import client, supervisor
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure

BOUND = 0.05  # the client's silence bound, shrunk: the tests never wait out twenty minutes


@pytest.fixture()
def silent(monkeypatch):
    """The silence bound a fraction of a second, so a quiet turn shows Needs you at once."""
    monkeypatch.setattr(client, "SILENT", BOUND)


def test_a_silent_turn_waits_on_the_user(silent, fake, task):
    start(task, "HANG on the first line")

    until("the turn is marked silent", lambda: "silent" in (status(task) or {}))
    assert status(task) == {"status": "waiting", "silent": 0,
                            "detail": "No word from the agent for 0 minutes"}
    assert supervisor.in_flight() == 1  # still the agent's turn: it may come back


def test_silent_turn_names_last_tool(silent, fake, task):
    # The last tool call stays beside the elapsed silence: a turn wedged after one says what it was
    # doing, not just that it went quiet.
    start(task, "WAIT on the tests")

    until("the turn is marked silent", lambda: "silent" in (status(task) or {}))
    assert status(task) == {"status": "waiting", "silent": 0,
                            "detail": "No word from the agent for 0 minutes (last: Run the tests again)"}


def test_still_working_resets_heard_at(silent, fake, task):
    # The drawer's still-working press: the silence count starts again from the press, so the flag
    # does not re-mark at the next poll, and the mark is gone now.
    session = start(task, "HANG on the first line")
    until("the turn is marked silent", lambda: "silent" in (status(task) or {}))
    agent = supervisor.holding(session)
    assert agent is not None
    before = agent._heard_at

    assert agent.still_working() is True
    assert agent._heard_at > before  # the count restarts, not just the mark clearing
    until("the flag clears", lambda: status(task) == {"status": "working"})
    assert agent.still_working() is False  # nothing silent is left to clear


def test_a_silent_turn_that_speaks_again_is_working(silent, monkeypatch, task):
    speak = threading.Event()

    def holds_then_speaks(fake, process):
        speak.wait(SOON)
        fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1",
                              "title": "Back at it", "status": "in_progress"})
        return fake.held()

    fake = FakeAgent(turns={"SPEAK": holds_then_speaks})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    try:
        start(task, "SPEAK when you can")
        until("the turn is silent", lambda: "silent" in (status(task) or {}))

        speak.set()

        until("the update makes it working again",
              lambda: status(task) == {"status": "working", "detail": "Back at it"})
    finally:
        supervisor.end_all(0.5)



def test_a_reply_to_a_silent_turn_interrupts_it(silent, fake, task):
    session = start(task, "HANG on the first line")
    until("the turn is silent", lambda: "silent" in (status(task) or {}))

    assert supervisor.send(session, "here is what you needed") is None

    until("the reply is prompted", lambda: fake.prompts()[-1:] == ["here is what you needed"])
    assert fake.methods()[-2:] == ["session/cancel", "session/prompt"]
    until("the reply's turn ends", lambda: status(task) == {"status": "idle"})



def test_any_word_from_the_agent_returns_the_turn_to_working(silent, monkeypatch, task):
    # The mark is the turn's quiet spell, not its tool calls: a message chunk, a thought chunk,
    # a plan in any state and a tool call alike end it.
    updates: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def speaks_when_given(fake, process):
        while (update := updates.get()) is not None:
            fake.update(process, update)
        return fake.held()

    words: list[dict[str, Any]] = [
        {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "still here"}},
        {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking it over"}},
        {"sessionUpdate": "plan", "entries": [{"content": "Read the code", "status": "completed"}]},
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Back at it", "status": "in_progress"},
    ]
    fake = FakeAgent(turns={"MUM": speaks_when_given})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    try:
        start(task, "MUM is the word")
        for word in words:
            until("the turn is silent", lambda: "silent" in (status(task) or {}))
            updates.put(word)
            until("the word makes it working",
                  lambda: (status(task) or {}).get("status") == "working")
        updates.put(None)
        fake.release()
        until("the turn ends", lambda: status(task) == {"status": "idle"})
    finally:
        supervisor.end_all(0.5)



def test_a_text_queued_before_the_mark_waits_for_the_turn(silent, monkeypatch, task):
    # A text already queued while the turn spoke waits for the turn's end, as it did before the
    # watch: the mark it later gets does not turn it into an interrupt.
    def hush(fake, process):
        return fake.held()  # a silent turn the test ends with release()

    fake = FakeAgent(turns={"HUSH": hush})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    try:
        session = start(task, "HUSH now")
        until("the turn runs", lambda: (status(task) or {}).get("status") == "working")
        assert supervisor.send(session, "queued while working") is None

        until("the turn is silent", lambda: "silent" in (status(task) or {}))
        marked = time.monotonic()
        until("an interrupt would have shown", lambda: time.monotonic() > marked + 10 * BOUND)
        assert "session/cancel" not in fake.methods()
        assert fake.prompts() == ["HUSH now"]

        fake.release()

        until("the queued text is the next prompt",
              lambda: fake.prompts()[-1:] == ["queued while working"])
        assert "session/cancel" not in fake.methods()
        until("the turns end", lambda: status(task) == {"status": "idle"})
    finally:
        supervisor.end_all(0.5)



@pytest.mark.slow  # wall clock: the request and the answer each get a watch poll to show
def test_the_count_restarts_at_the_answer_to_a_request(monkeypatch, fake, task):
    # A request open past the bound stays the wait the board shows; av's answer restarts the
    # silence count, so the turn does not read silent at once. A two-second bound keeps the two
    # sides apart: a count from the request's arrival marks within one poll (at most a second)
    # of the answer, a count from the answer not before two.
    monkeypatch.setattr(client, "SILENT", 2.0)
    session = start(task, "ABANDON the build")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    asked = time.monotonic()
    until("the bound passes", lambda: time.monotonic() > asked + 1.25 * 2.0)

    assert supervisor.answer(session, fake.asked[-1], "yes") is None
    answered = time.monotonic()
    until("the answer ends the wait", lambda: (status(task) or {}).get("status") == "working")

    until("a count from the request would have marked",
          lambda: time.monotonic() > answered + 0.75 * 2.0)

    assert (status(task) or {}).get("status") == "working"



def test_a_turn_that_keeps_talking_is_never_silent(silent, monkeypatch, task):
    # red-first: exempt preservation; a talking turn was never marked before this change either,
    # and this pins that its words keep the watch from firing.
    def chatty(fake, process):
        for i in range(6):
            fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": f"t{i}",
                                  "title": f"step {i}", "status": "in_progress"})
            time.sleep(client.SILENT / 4)  # the agent's own pace: a word each quarter of the bound
        return "end_turn"

    fake = FakeAgent(turns={"CHATTY": chatty})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    shown = []
    try:
        start(task, "CHATTY away", on_change=lambda bead: shown.append(status(task)))

        until("the turn ends", lambda: status(task) == {"status": "idle"})

        assert len([s for s in shown if s and s["status"] == "working"]) > 1
        assert all("silent" not in s for s in shown if s)
    finally:
        supervisor.end_all(0.5)



def test_a_permission_request_is_not_silence(silent, fake, task):
    # red-first: exempt preservation; a turn waiting on its request already showed Needs you
    # before this change, and the request must remain what the turn waits on.
    start(task, "ASK before deleting")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    asked = time.monotonic()

    until("the bound passes", lambda: time.monotonic() > asked + 3 * BOUND)

    [asked_at] = [entry["at"] for entry in supervisor.activity(task["project"], "p-1") if entry["kind"] == "permission"]
    assert status(task) == {"status": "waiting", "request": {
        "id": 1001, "kind": "execute", "title": "Delete the build folder", "shown": "```\nrm -rf build\n```",
        "allow": "yes", "deny": "no", "asked_at": asked_at,
    }}



def test_a_dropped_agent_is_never_marked_silent(silent, fake, task):
    # red-first: exempt preservation; a dropped agent failed with its cause before this change,
    # and the watch must never turn that into a wait on the user.
    start(task, "HANG for a word")
    until("the turn runs", lambda: (status(task) or {}).get("status") == "working")
    fake.process.say({"jsonrpc": "2.0", "method": "session/update", "params": ["not", "an", "object"]})
    until("the agent is dropped", lambda: (status(task) or {}).get("status") == "failed")
    dropped = time.monotonic()

    until("the bound passes", lambda: time.monotonic() > dropped + 3 * BOUND)

    assert "silent" not in status(task)
    assert "sent a message av could not read" in status(task)["cause"]

