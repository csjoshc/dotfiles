"""A note or a thoughts file the system will not read or write (routes/riddle.py): each route of the note's page
and the agent's POST /api/thought answer a refusal of the kind `system`, in a sentence that names the file by
its name and never by its path, and nothing is written, filed or told. The requests are sent to the in-process
listeners (`servers`, in tests/av/conftest.py). The acts render with the real cmark-gfm and write files under
tmp_path, so these are not pure."""

import os
import queue
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from avlib import deliver, pages, threads
from avlib.riddle import acts
from avlib.routes import riddle
from riddle_acts_support import ASKS, SHOWN
from riddle_image_routes_test import DRAWN, got
from riddle_routes_test import PRESS, TURN, asked
from riddle_thought_api_test import post
from server_support import show

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
# A mode keeps root from no file, so a test that takes a file's mode away shows nothing when root runs it.
not_root = pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root may read any file")

SAYS = {"text": ASKS, "quote": SHOWN}


@pytest.mark.parametrize("route", ["press", "drawing"])
def test_a_missing_drawing_palette_is_not_a_refused_file_write(note, tmp_path, monkeypatch, route):
    acts.say(note, DRAWN)
    monkeypatch.setattr(pages, "_REPO", tmp_path)

    with pytest.raises(FileNotFoundError):
        if route == "press":
            riddle.press(str(note), {"id": 1, "act": "dismiss"})
        else:
            riddle.get(str(note), "/drawing/1/0/1.dark.svg", "")
    if route == "press":
        assert acts.show(note)["thoughts"][0]["state"] == "dismissed"


@pytest.fixture()
def its_page(servers, note) -> Iterator[tuple[int, str, queue.Queue]]:
    """A page opened for the note: the API port, the page's signed id, and the queue of the events it is sent."""
    signed = show(servers, note)["id"]
    told = deliver.subscribe(signed)
    yield servers, signed, told
    deliver.unsubscribe(signed, told)


def refused(servers: int, signed: str, note: Path) -> dict[str, Any]:
    """What each way into the note's thoughts answers, by its name: the page's turn, press and read, the
    agent's say and show, and the page's export, whose refusal is its sentence as text under 409."""
    return {
        "turn": asked(signed, "POST", "turn", TURN),
        "press": asked(signed, "POST", "thought", PRESS),
        "thoughts": asked(signed, "GET", "thoughts"),
        "say": (200, post(servers, note, "say", answer=SAYS)),
        "show": (200, post(servers, note, "show")),
        "export": asked(signed, "GET", "export?thoughts=0"),
    }


def in_words(said: str) -> dict[str, Any]:
    """Those answers when each is the refusal of that sentence."""
    refusal = 200, {"ok": False, "kind": "system", "said": said}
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
    refusal = 200, {"ok": False, "kind": "system", "said": said}

    # The note's folder takes no new file: the note reads, and its thoughts cannot be put beside it.
    tmp_path.chmod(0o555)
    try:
        answers = [asked(signed, "POST", "turn", TURN), (200, post(servers, note, "say", answer=SAYS))]
        read = asked(signed, "GET", "thoughts")
    finally:
        tmp_path.chmod(0o755)

    assert answers == [refusal, refusal]
    assert (read[0], read[1]["ok"], read[1]["thoughts"]) == (200, True, [])
    assert not note.with_name("launch.md.riddle.json").exists()
    assert threads.journal_path(str(note)).read_bytes() == b"" and list(told.queue) == []
