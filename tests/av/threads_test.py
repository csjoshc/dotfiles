"""The thread journal's replay and state machine. Pure: no process starts."""

import shutil
from pathlib import Path

import pytest
from avlib import server, threads

pytestmark = pytest.mark.pure

FIXTURES = Path(__file__).parent / "fixtures"


def make(tmp_path):
    return threads.Thread(str(tmp_path / "note.md"))


def test_request_starts_held(tmp_path):
    th = make(tmp_path)
    req = th.add_request("chat", "hello")
    assert req.status == "held"
    assert th.held() == [req]


def test_delivered_then_phases(tmp_path):
    th = make(tmp_path)
    req = th.add_request("chat", "hello")
    th.mark_delivered([req.id])
    assert req.status == "waiting"
    th.phase([req.id], "start")
    assert req.status == "working"
    th.phase([req.id], "done", "all set")
    assert req.status == "done"
    assert not th.unfinished()


def test_journal_replay(tmp_path):
    th = make(tmp_path)
    req = th.add_request("comment", "fix this", {"selection": "a word"})
    th.mark_delivered([req.id])
    th.phase([req.id], "progress", "looking")
    again = make(tmp_path)
    r = again.requests[req.id]
    assert r.delivered and r.status == "working"
    assert r.args["selection"] == "a word"
    assert again.held() == []


def test_outgoing_format(tmp_path):
    path = str(tmp_path / "note.md")
    th = threads.Thread(path)
    th.add_request("chat", "say hi")
    th.add_request("comment", "unclear", {"selection": "the bit", "prefix": "pre", "suffix": "post"})
    out = server.outgoing(th, "doc")
    assert out.startswith(f"Doc requests for {path} (answer on the page with av message respond")
    assert "Request " in out
    assert 'a comment on the passage "the bit" (after "pre", before "post")' in out
    assert "say hi" in out


def test_held_requests_go_out_together(tmp_path):
    th = make(tmp_path)
    a = th.add_request("chat", "one")
    b = th.add_request("chat", "two")
    th.mark_delivered([a.id, b.id])
    assert server.outgoing(th, "doc").count("Request ") == 0  # nothing left to send
    th.add_request("chat", "three")
    assert "three" in server.outgoing(th, "doc")


def test_interrupt_working(tmp_path):
    th = make(tmp_path)
    req = th.add_request("chat", "job")
    th.mark_delivered([req.id])
    th.phase([req.id], "start")
    assert make(tmp_path).interrupt_working() == 1
    assert make(tmp_path).requests[req.id].status == "interrupted"


def test_bad_kind_and_phase(tmp_path):
    th = make(tmp_path)
    with pytest.raises(ValueError):
        th.add_request("bogus", "x")
    with pytest.raises(ValueError):
        th.phase([], "bogus")


def test_a_recorded_journal_renders_the_recorded_messages():
    # red-first: exempt preservation; the fixtures are a journal the code before the kinds registry wrote
    # and the two messages it rendered from it, and the same bytes must come out after.
    subject = "/Users/reviewer/notes/release plan.md"
    journal = threads.journal_path(subject)
    journal.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "recorded-journal.jsonl", journal)
    thread = threads.Thread(subject)
    for label in ("doc", "page"):
        assert server.outgoing(thread, label).encode() == (FIXTURES / f"recorded-{label}-message.txt").read_bytes()
