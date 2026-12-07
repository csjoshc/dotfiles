"""A request may come with an id its sender made, and a thread that has the id files nothing again:
a turn sent twice is filed once and reaches the bound session once. Pure: no process starts."""

import contextlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from avlib import claude, deliver, registry, threads

pytestmark = pytest.mark.pure

SESSION = "sess-1"
# Two ids as a page makes them.
FIRST, SECOND = "0123456789abcdef01234567", "89abcdef0123456789abcdef"


@pytest.fixture()
def subject(tmp_path) -> str:
    """The thread of a file."""
    doc = tmp_path / "note.md"
    doc.write_text("x")
    return deliver.thread_key(str(doc))


@pytest.fixture()
def posted(subject, monkeypatch) -> list[str]:
    """A Claude session bound to the thread, its inbox a recorder: the text of each message posted to it."""
    texts: list[str] = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/claude.sock" if sid == SESSION else None)
    monkeypatch.setattr(claude, "post", lambda sock, text: texts.append(text))
    registry.note_session(registry.SessionIdentity(SESSION, "claude"))
    registry.bind(subject, SESSION)
    return texts


def turn() -> list[dict]:
    """One turn of two requests, each with the id its sender made."""
    return [
        {"kind": "chat", "text": "one", "id": FIRST},
        {"kind": "comment", "text": "two", "args": {"selection": "a word"}, "id": SECOND},
    ]


def request_lines(posted: list[str]) -> list[str]:
    """The request line of every request the session was sent, over all its messages."""
    return [line for text in posted for line in text.splitlines() if line.startswith("Request ")]


def filed(subject: str) -> list[dict]:
    """The request events a thread's journal holds, in the order they were written."""
    events = [json.loads(line) for line in threads.journal_path(subject).read_text().splitlines()]
    return [event for event in events if event["type"] == "request"]


def test_a_turn_filed_twice_is_one_turn(subject, posted):
    first = deliver.submit_requests(subject, turn())
    again = deliver.submit_requests(subject, turn())
    assert [request["id"] for request in first["requests"]] == [FIRST, SECOND]
    # The repeat reads as a success, and says how the two stand: the first call delivered them.
    assert again == {
        "requests": [
            {"id": FIRST, "kind": "chat", "status": "waiting"},
            {"id": SECOND, "kind": "comment", "status": "waiting"},
        ],
        "agentConnected": True,
    }
    assert [event["id"] for event in filed(subject)] == [FIRST, SECOND]
    assert len(posted) == 1
    assert request_lines(posted) == [f"Request {FIRST}: a message", f"Request {SECOND}: a passage"]


def test_only_what_the_thread_lacks_is_filed(subject, posted):
    deliver.submit_requests(subject, [{"kind": "chat", "text": "as first sent", "id": FIRST}])
    answer = deliver.submit_requests(subject, turn())
    assert [request["id"] for request in answer["requests"]] == [FIRST, SECOND]
    assert [(event["id"], event["text"]) for event in filed(subject)] == [(FIRST, "as first sent"), (SECOND, "two")]
    # A message for each call, and the second holds only the request the thread lacked.
    assert len(posted) == 2
    assert request_lines(posted[:1]) == [f"Request {FIRST}: a message"]
    assert request_lines(posted[1:]) == [f"Request {SECOND}: a passage"]



def test_two_calls_at_once_file_each_request_once(subject, monkeypatch):
    # Each call, once it has read the journal, waits there for the other to have read it too: unless reading
    # it, looking for the ids and appending are one step, both find a thread without them. A call the other
    # does not join within a quarter of a second goes on alone: the other is kept out until this one is done.
    read = threads.Thread.__init__
    both_read, waited = threading.Barrier(2, timeout=0.25), set()

    def read_and_wait(self, subject):
        read(self, subject)
        if threading.get_ident() not in waited:
            waited.add(threading.get_ident())
            with contextlib.suppress(threading.BrokenBarrierError):
                both_read.wait()

    monkeypatch.setattr(threads.Thread, "__init__", read_and_wait)
    with ThreadPoolExecutor(2) as calls:
        answers = list(calls.map(lambda _: deliver.submit_requests(subject, turn()), range(2)))
    assert [[request["id"] for request in answer["requests"]] for answer in answers] == [[FIRST, SECOND]] * 2
    assert [event["id"] for event in filed(subject)] == [FIRST, SECOND]



def test_a_turn_with_no_ids_is_filed_as_today(subject):
    # red-first: exempt preservation: a caller that sends no id is filed as it was before one could be sent.
    no_ids: list[dict] = [
        {"kind": "chat", "text": "one"},
        {"kind": "comment", "text": "two", "args": {"selection": "a word"}},
    ]
    answers = [deliver.submit_requests(subject, no_ids), deliver.submit_requests(subject, no_ids)]
    made = [request["id"] for answer in answers for request in answer["requests"]]
    assert len(made) == 4 and len(set(made)) == 4
    assert all(re.fullmatch("[0-9a-f]{24}", rid) for rid in made)
    assert [event["id"] for event in filed(subject)] == made
    assert [event["text"] for event in filed(subject)] == ["one", "two", "one", "two"]



def test_a_malformed_id_refuses_the_whole_turn(subject):
    upper_case = [{"kind": "chat", "text": "one", "id": FIRST}, {"kind": "chat", "text": "two", "id": SECOND.upper()}]
    with pytest.raises(ValueError, match="a request's id must be 24 lower-case hex characters"):
        deliver.submit_requests(subject, upper_case)
    assert threads.Thread(subject).requests == {}



def test_a_turn_that_names_an_id_twice_files_nothing(subject, posted):
    # Filed one by one, the second would count as a repeat of the first: dropped, and the call a success.
    twice = [request | {"id": FIRST} for request in turn()]
    with pytest.raises(ValueError, match="two requests of one turn must not carry the same id"):
        deliver.submit_requests(subject, twice)
    assert not threads.journal_path(subject).exists()
    assert posted == []

