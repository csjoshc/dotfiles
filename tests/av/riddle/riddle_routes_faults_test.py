"""A note or a thoughts file the system will not read or write (routes/riddle.py): each route of the note's page
and the agent's POST /api/thought answer a refusal of the kind `system`, in a sentence that names the file by
its name and never by its path, and nothing is written, filed or told. And a turn whose thread is read back
without a request it just filed is answered and told all the same. The requests are sent to the in-process
listeners (`servers`, in tests/av/conftest.py). The acts render with the real cmark-gfm and write files under
tmp_path, so these are not pure."""

import errno
import json
import os
import queue
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from avlib import deliver, doc_css, render, server, threads
from avlib.riddle import acts, store
from avlib.routes import riddle, riddle_read
from riddle_acts_support import ASKS, SHOWN
from riddle_image_routes_test import DRAWN, got
from riddle_routes_test import FIRST, PRESS, SECOND, TURN, WAITING, asked
from routes_api_app_test import listed_as_pending
from server_support import call, show
from sim_support2 import shows

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
# A mode keeps root from no file, so a test that takes a file's mode away shows nothing when root runs it.
not_root = pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root may read any file")

SAYS = {"text": ASKS, "quote": SHOWN}


@pytest.mark.parametrize("route", ["press"])
def test_a_missing_drawing_palette_is_not_a_refused_file_write(note, tmp_path, monkeypatch, route):
    acts.say(note, DRAWN)
    monkeypatch.setattr(doc_css, "TOKYO_NIGHT", {})

    with pytest.raises(KeyError):
        if route == "press":
            riddle.press(str(note), {"id": 1, "act": "dismiss"})
        else:
            riddle_read.get(str(note), "/drawing/1/0/1.dark.svg", "")
    if route == "press":
        assert acts.show(note)["thoughts"][0]["state"] == "dismissed"


@pytest.fixture()
def its_page(servers, note) -> Iterator[tuple[int, str, queue.Queue]]:
    """A page opened for the note: the API port, the page's signed id, and the queue of the events it is sent."""
    signed = show(servers, note)["id"]
    told = deliver.subscribe(signed)
    yield servers, signed, told
    deliver.unsubscribe(signed, told)


def rendered(servers: int, signed: str, note: Path) -> dict[str, Any]:
    """What each way into the note's thoughts that renders the note answers, by its name: the page's turn,
    press and read, and the agent's say and show."""
    return {
        "turn": asked(signed, "POST", "turn", TURN),
        "press": asked(signed, "POST", "thought", PRESS),
        "thoughts": asked(signed, "GET", "thoughts"),
        "say": posted(servers, note, "say", answer=SAYS),
        "show": posted(servers, note, "show"),
    }


def posted(servers: int, note: Path, act: str, **more: Any) -> tuple[int, Any]:
    """(status, answer) of `POST /api/thought` for `act`, read as `asked` reads the page routes'."""
    status, answer = call(servers, "/api/thought", {"path": str(note), "act": act, **more})
    return status, json.loads(answer)


def refused(servers: int, signed: str, note: Path) -> dict[str, Any]:
    """What each way into the note's thoughts answers, by its name: those, and the page's export, which
    renders nothing and whose refusal is its sentence as text under 409."""
    return rendered(servers, signed, note) | {"export": asked(signed, "GET", "export?thoughts=0")}


def in_words(said: str) -> dict[str, Any]:
    """Those answers when each is the refusal of that sentence."""
    refusal = 400, {"done": False, "kind": "system", "said": said}
    return dict.fromkeys(("turn", "press", "thoughts", "say", "show"), refusal) | {"export": (409, said)}


@not_root
def test_a_note_the_system_will_not_read_is_refused_in_words(note, its_page):
    servers, signed, told = its_page
    acts.say(note, DRAWN)
    kept = note.with_name("launch.md.riddle.json").read_bytes()

    note.chmod(0)
    try:
        answers = refused(servers, signed, note)
        image = got(signed, "drawing/1/0/1.dark.svg")
    finally:
        note.chmod(0o644)

    assert answers == in_words("launch.md cannot be read: Permission denied")
    # A step of a drawing is made from the thoughts file alone, so it is served as before.
    assert (image[0], image[1]["Content-Type"]) == (200, "image/svg+xml")
    # Nothing was written or filed, and the page was told nothing.
    assert note.with_name("launch.md.riddle.json").read_bytes() == kept
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



def test_a_thoughts_file_the_system_will_not_read_is_refused_in_words(note, its_page):
    servers, signed, told = its_page
    # A directory is under the thoughts file's name, so nothing can open it.
    kept = note.with_name("launch.md.riddle.json")
    kept.mkdir()
    said = "launch.md.riddle.json cannot be read: Is a directory"

    assert refused(servers, signed, note) == in_words(said)
    # The stored thoughts are read for an export without them too, and for a step of a drawing.
    for route in ("export?thoughts=1", "drawing/1/0/1.dark.svg"):
        status, headers, body = got(signed, route)
        assert (status, headers["Content-Type"], body.decode()) == (409, "text/plain; charset=utf-8", said), route
    assert list(kept.iterdir()) == []
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



@not_root
def test_a_thoughts_file_the_system_will_not_write_is_refused_in_words(note, its_page, tmp_path):
    servers, signed, told = its_page
    said = "launch.md.riddle.json cannot be written: Permission denied"
    refusal = 400, {"done": False, "kind": "system", "said": said}

    # The note's folder takes no new file: the note reads, and its thoughts cannot be put beside it.
    tmp_path.chmod(0o555)
    try:
        answers = [asked(signed, "POST", "turn", TURN), posted(servers, note, "say", answer=SAYS)]
        read = asked(signed, "GET", "thoughts")
    finally:
        tmp_path.chmod(0o755)

    assert answers == [refusal, refusal]
    assert (read[0], read[1]["ok"], read[1]["thoughts"]) == (200, True, [])
    assert not note.with_name("launch.md.riddle.json").exists()
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



def test_a_render_the_system_will_not_start_is_said_of_no_file(note, its_page, monkeypatch):
    servers, signed, told = its_page

    def out_of_descriptors(raw: bytes) -> str:
        raise OSError(errno.EMFILE, "Too many open files")  # as starting cmark-gfm fails with none left

    monkeypatch.setattr(render, "render_bytes", out_of_descriptors)
    answers = rendered(servers, signed, note)

    # No file was read or written when it failed, on a read as on a write: the sentence names the note
    # and what the system said, and says of no file that it cannot be read or written.
    refusal = 400, {"done": False, "kind": "system", "said": "launch.md: the system said: Too many open files"}
    assert answers == dict.fromkeys(answers, refusal)
    assert not note.with_name("launch.md.riddle.json").exists()
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



def test_a_system_error_with_no_reason_of_the_systems_is_said_without_its_own_text(note, its_page, monkeypatch, tmp_path):
    servers, signed, told = its_page

    def bare(raw: bytes) -> str:
        raise OSError(f"could not lock {note}")  # one argument: no reason of the system's, and its text holds a path

    monkeypatch.setattr(render, "render_bytes", bare)
    answers = rendered(servers, signed, note)

    assert answers == dict.fromkeys(answers, (400, {"done": False, "kind": "system", "said": "launch.md: a system error"}))
    assert str(tmp_path) not in json.dumps(answers)
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



@pytest.mark.parametrize(
    "error, why",
    [(OSError(errno.ENOSPC, "No space left on device"), "No space left on device"), (OSError("no room under /a/whole/path"), "a system error")],
    ids=["no-file-named", "no-reason-of-the-systems"],
)
def test_an_error_out_of_the_thoughts_files_write_is_said_of_that_file(error, why, note, its_page, monkeypatch):
    servers, signed, told = its_page

    def fails(*args: Any, **named: Any) -> Any:
        raise error

    # The store makes the new file beside the note first: the write fails there, with no file named.
    monkeypatch.setattr(tempfile, "mkstemp", fails)
    answers = [asked(signed, "POST", "turn", TURN), posted(servers, note, "say", answer=SAYS)]

    refusal = 400, {"done": False, "kind": "system", "said": f"launch.md.riddle.json cannot be written: {why}"}
    assert answers == [refusal, refusal]
    assert not note.with_name("launch.md.riddle.json").exists()
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []



def test_a_turn_whose_thread_is_read_back_without_its_request_is_answered_and_told(note, its_page, monkeypatch):
    servers, signed, told = its_page
    flush = deliver.try_flush

    def torn(subject: str) -> bool:
        """Files the turn, then the line of its first request is cut short in the journal: what a second
        server that writes during a restart can leave. A read skips such a line."""
        journal = threads.journal_path(subject)
        first, rest = journal.read_bytes().split(b"\n", 1)
        journal.write_bytes(first[: len(first) // 2] + b"\n" + rest)
        return flush(subject)

    monkeypatch.setattr(deliver, "try_flush", torn)
    status, answer = asked(signed, "POST", "turn", TURN)

    # The thoughts were written by then: the turn is answered, with each request as the delivery filed it
    # where the thread no longer has it, and the page is told its thoughts.
    held = [{"id": sent, "kind": "riddle", "status": "held"} for sent in (FIRST, SECOND)]
    assert status == 200, answer
    assert (answer["ok"], answer["requests"], answer["thoughts"]) == (True, held, shows(*WAITING))
    assert list(told.queue)[-1] == ("thoughts", {"thoughts": answer["thoughts"], "rev": answer["rev"]})
    assert list(threads.Thread(str(note)).requests) == [SECOND]
    assert [req["id"] for req in listed_as_pending(servers, path=str(note))] == [SECOND]
    assert [thought["waiting"] for thought in acts.show(note)["thoughts"]] == [False, True]

    # A retry restores the lost request. Its thought must wait before the next pending read.
    monkeypatch.setattr(deliver, "try_flush", flush)
    deliver.respond(str(note), "done", [SECOND], None)
    assert [req["id"] for req in listed_as_pending(servers, path=str(note))] == []
    status, retry = asked(signed, "POST", "turn", TURN)
    assert status == 200 and [req["status"] for req in retry["requests"]] == ["held", "done"]
    assert [thought["waiting"] for thought in retry["thoughts"]] == [True, False]
    assert told.queue[-1] == ("thoughts", {"thoughts": retry["thoughts"], "rev": retry["rev"]})
    assert asked(signed, "POST", "thought", PRESS)[0] == 400
    assert asked(signed, "POST", "thought", {**PRESS, "act": "dismiss"})[0] == 400



def test_pending_repairs_lost_and_stale_waits_before_restart(note, its_page):
    port, signed, told = its_page
    assert asked(signed, "POST", "turn", TURN)[0] == 200
    deliver.respond(str(note), "done", [SECOND], None)

    def lose_wait(data):
        del data["thoughts"][0]["messages"][0]["waiting"]
        return data

    store.write(note, lose_wait)
    assert [req["id"] for req in listed_as_pending(port, path=str(note))] == [FIRST]
    repaired = acts.show(note)
    assert [thought["waiting"] for thought in repaired["thoughts"]] == [True, False]
    assert told.queue[-1] == ("thoughts", repaired)
    for act in ("resolve", "dismiss"):
        assert asked(signed, "POST", "thought", {"id": 1, "act": act})[0] == 400

    count = told.qsize()
    assert [req["id"] for req in listed_as_pending(port, path=str(note))] == [FIRST]
    assert told.qsize() == count
    server.sweep_interrupted()
    assert acts.show(note) == repaired


def test_pending_omits_answers_and_declines_even_if_their_journal_close_was_lost(note, its_page):
    port, signed, _ = its_page
    assert asked(signed, "POST", "turn", TURN)[0] == 200
    acts.none(note, FIRST)
    acts.say(note, {"text": "The answer."}, SECOND)
    before = acts.show(note)

    assert listed_as_pending(port, path=str(note)) == []
    assert acts.show(note) == before
    assert [msg["by"] for msg in before["thoughts"][1]["messages"]] == ["you", "riddle"]
    assert before["thoughts"][0]["messages"][0]["none"]


def test_pending_under_a_second_spelling_preserves_the_first_pages_waits(note, its_page):
    port, signed, _ = its_page
    alias = note.with_name(note.name.upper())
    if not alias.exists():
        pytest.skip("this volume tells the two spellings apart")
    show(port, alias)
    assert asked(signed, "POST", "turn", TURN)[0] == 200

    assert [req["id"] for req in listed_as_pending(port, path=str(alias))] == [FIRST, SECOND]
    server.sweep_interrupted()
    assert [thought["waiting"] for thought in acts.show(note)["thoughts"]] == [True, True]


def test_pending_still_lists_live_calls_when_the_repair_cannot_render(note, its_page, monkeypatch):
    port, signed, _ = its_page
    assert asked(signed, "POST", "turn", TURN)[0] == 200
    acts.none(note, FIRST)
    deliver.respond(str(note), "done", [SECOND], None)
    deliver.submit_request(str(note), "chat", "Still due.")

    def unavailable(raw):
        raise OSError(errno.EMFILE, "Too many open files")

    monkeypatch.setattr(render, "render_bytes", unavailable)
    assert [req["text"] for req in listed_as_pending(port, path=str(note))] == ["Still due."]
