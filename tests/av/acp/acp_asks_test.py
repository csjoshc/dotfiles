"""An ended turn's status says whether it asks and why it stopped: `asks` when the turn's last
message is a question, `reason` the ACP stop reason when it is not end_turn (acp/client.py's
`_ended_turn`), against the in-process fake agent (fake_acp.py). Pure: no process starts."""

import pytest
from acp_support import start, status, until
from avlib.acp import client, supervisor
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


@pytest.fixture()
def scripted(monkeypatch):
    """Makes the fake agent every start or resume spawns; whatever a test leaves running is ended after it."""

    def make(**given):
        fake = FakeAgent(**given)
        monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
        return fake

    yield make
    supervisor.end_all(0.5)


def chunk(text):
    return {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}


def _said(text):
    """A turn's script: the agent sends `text` as its last message and ends its own turn."""

    def turn(fake, process):
        fake.update(process, chunk(text))
        return "end_turn"

    return turn


def test_an_ended_turn_says_whether_it_asks(scripted, task):
    fake = scripted(turns={
        "PLAIN": _said("It is done."),
        "QUERY": _said("Which way should I take? *"),
    })

    session = start(task, "PLAIN now")
    until("the statement's turn ends", lambda: status(task) == {"status": "idle"})

    assert supervisor.send(session, "QUERY now") is None
    until("the question's turn ends", lambda: status(task) == {"status": "idle", "asks": True})

    # A Markdown closer or quote after the mark is trimmed first: this still asks.
    assert supervisor.last_message(task["project"], task["bead"]) == "Which way should I take? *"
    assert len(fake.prompts()) == 2


@pytest.mark.parametrize("said", ["Which way?\n", "Which way?\t", "Which way?\r\n", "**Shall I go on?**\n"])
def test_a_question_trimmed_of_trailing_whitespace_still_asks(scripted, task, said):
    """Every trailing whitespace character is trimmed, not a space alone: `?` followed by a newline,
    a tab or a carriage return and a newline still asks, as does one under closing emphasis."""
    scripted(turns={"QUERY": _said(said)})

    start(task, "QUERY now")
    until("the question's turn ends", lambda: status(task) == {"status": "idle", "asks": True})



def test_an_ended_turn_says_why_it_stopped(scripted, task):
    scripted(turns={"LONG": lambda fake, process: "max_tokens"})

    start(task, "LONG answer")
    until("the turn ends cut off", lambda: status(task) == {"status": "idle", "reason": "max_tokens"})



def test_a_cancelled_end_says_why_it_stopped(scripted, task, monkeypatch):
    monkeypatch.setattr(client, "SILENT", 0.05)
    fake = scripted()
    seen = []
    session = start(task, "HANG on the first line",
                    on_change=lambda bead: seen.append(dict(status(task) or {})))
    until("the turn is silent", lambda: "silent" in (status(task) or {}))

    assert supervisor.send(session, "interrupt it") is None
    until("the interrupt's own turn ends", lambda: status(task) == {"status": "idle"})

    assert {"status": "idle", "reason": "cancelled"} in seen
    assert fake.prompts() == ["HANG on the first line", "interrupt it"]

