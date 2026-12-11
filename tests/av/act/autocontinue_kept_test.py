"""act/autocontinue.py's kept state: the question a turn ended with and the continues sent in a
row, kept on the bead so a restarted server carries them on (`runs.ASKED`, `runs.CONTINUES`).
Pure: the tracker and the agents are in memory, as in autocontinue_test.py."""

import threading
import time
from pathlib import Path

import pytest
from act_support import Agents, Host, Tracker, meta
from avlib.acp import supervisor
from avlib.act import autocontinue
from avlib.act.landing import step
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure



def _said(text: str):
    """A turn's script: the agent says `text` as its last message and ends its own turn."""

    def turn(fake, process):
        fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})
        return "end_turn"

    return turn



def test_a_question_is_kept_off_the_status_tellers_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The asks branch runs on hooks' one shared teller thread: the bd write that keeps the question
    waits on a thread of its own, so a slow tracker stalls no other task's status telling. The
    in-memory flag is still set before `status` returns."""
    entered, release, done = threading.Event(), threading.Event(), threading.Event()

    def held(project: Path, bead: str):
        entered.set()
        assert release.wait(5)
        done.set()
        return None

    monkeypatch.setattr(autocontinue.runs, "set_asked", held)
    auto = autocontinue
    try:
        begin = time.monotonic()
        auto.status(tmp_path, "t-1", {"status": "idle", "asks": True})
        assert time.monotonic() - begin < 1, "status waited on the kept write"
        assert (str(tmp_path), "t-1") in auto._ASKED
        assert entered.wait(5)
    finally:
        release.set()
        assert done.wait(5)
        with auto._LOCK:
            auto._ASKED.discard((str(tmp_path), "t-1"))
            auto._RESET.discard((str(tmp_path), "t-1"))



def test_a_kept_question_survives_an_aborted_end_and_is_spent_at_the_next_judgement(
        tracker: Tracker, host: Host, agents: Agents, monkeypatch: pytest.MonkeyPatch):
    """A question an earlier process kept (`av_asked`) protects across a restart until an end is
    actually judged under the lock: an end the cap stops sends nothing and spends nothing, so the
    question still stands for the next end - which, judged and continued, spends it."""
    bead = tracker.bd.create("QUERY its turn")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={
        "QUERY": _said("Which way should I take?"),
        "PLAIN": _said("More of it is done."),
    })
    assert step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    session = meta(tracker, bead)["av_session"]
    auto = autocontinue

    agents.until("the question's turn ends", lambda: agents.status(bead) == {"status": "idle", "asks": True})
    agents.until("the question is kept", lambda: "av_asked" in tracker.bd.beads[bead]["metadata"])

    # The restart: this process's memory of the question is gone, the bead's keeping is not.
    key = (str(tracker.project), bead)
    with auto._LOCK:
        auto._ASKED.discard(key)
        auto._RESET.discard(key)
        auto._COUNT.pop(key, None)
        auto._ENDED.pop(key, None)

    # The cap stops the next end's send: judged, but nothing sent - and nothing spent.
    monkeypatch.setattr(auto, "AUTO_CONTINUES", 0)
    assert supervisor.send(session, "PLAIN now") is None
    agents.until("the plain turn ends", lambda: agents.status(bead) == {"status": "idle"})
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 2:
        time.sleep(0.01)
    assert len(fake.prompts()) == 2
    assert "av_asked" in tracker.bd.beads[bead]["metadata"]

    # The next quiet end is judged and continued: the kept question is spent there, and the count
    # of continues sent in a row is kept with it.
    monkeypatch.setattr(auto, "AUTO_CONTINUES", 3)
    assert supervisor.send(session, "PLAIN again") is None
    agents.until("the continue is prompted", lambda: len(fake.prompts()) == 4)
    assert auto.AUTO_CONTINUE_TEXT in fake.prompts()[-1]
    agents.until("the kept question is spent", lambda: "av_asked" not in tracker.bd.beads[bead]["metadata"])
    agents.until("the continue count is kept", lambda: "av_continues" in tracker.bd.beads[bead]["metadata"])
