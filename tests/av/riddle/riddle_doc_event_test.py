"""The `doc` event of a riddle note and the lock a page's writes share with it (routes/riddle.py): thoughts that
cannot be read do not hold the text back, a `doc` event never brings thoughts older than the page has, and a
page's write tells its pages before the next write starts. The requests are sent as a page's own shell sends
them to the in-process listeners (`servers`, in tests/av/conftest.py), and the watch is the server's own, one
look at a time. The acts render with the real cmark-gfm and write files under tmp_path, so these are not pure."""

import queue
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from functools import partial
from typing import Any

import pytest
from avlib import deliver, render
from avlib.riddle import acts
from riddle_acts_support import ASKS, NOTE, SHOWN, riddles, stored, thought
from riddle_routes_test import PRESS, TURN, asked, look, rewrite
from server_support import show

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")


@pytest.fixture()
def its_page(servers, note) -> Iterator[tuple[str, queue.Queue]]:
    """A page opened for the note: its signed id, and the queue of the events it is sent."""
    signed = show(servers, note)["id"]
    told = deliver.subscribe(signed)
    yield signed, told
    deliver.unsubscribe(signed, told)


def sent(told: queue.Queue) -> list[tuple[str, dict[str, Any]]]:
    """What the page was sent since the last call, in the order it was sent."""
    events = []
    while not told.empty():
        events.append(told.get_nowait())
    return events


@contextmanager
def held(
    patch: pytest.MonkeyPatch,
    owner: Any,
    name: str,
    meanwhile: Callable[[], Any],
    when: Callable[..., bool] = lambda *args: True,
) -> Iterator[None]:
    """From here on, the first call of `owner.name` that `when` takes is held: `meanwhile` is started on a thread
    of its own and given a third of a second to end, and then the call goes on. The block's end waits for
    `meanwhile` and raises what it raised.

    A test holds a call that is made under the lock of the writes, and `meanwhile` is what must wait for that
    lock: it cannot end in the time it is given, however long that is."""
    real = getattr(owner, name)
    started: list[Future] = []
    with ThreadPoolExecutor(max_workers=1) as another:

        def holds(*args: Any) -> Any:
            if when(*args):
                patch.setattr(owner, name, real)
                started.append(another.submit(meanwhile))
                wait(started, timeout=0.3)
            return real(*args)

        patch.setattr(owner, name, holds)
        yield
    for one in started:
        one.result()


def sends(event: str) -> Callable[..., bool]:
    """Whether a call of `deliver.publish` sends that event."""
    return lambda signed, name, data: name == event


def test_thoughts_that_cannot_be_read_do_not_hold_back_the_text(note, its_page):
    _, told = its_page
    kept = note.with_name("launch.md.riddle.json")
    look()  # the watch has seen the note as it is

    def changed(line: str) -> dict[str, Any]:
        """What the page is sent when the note gains that line: one `doc` event, which holds the new text."""
        rewrite(note, note.read_text() + f"\n{line}\n")
        look()
        [(name, event)] = sent(told)
        assert name == "doc" and line in event["html"]
        return event

    unread = {"layout": "riddle", "thoughts": None}
    # A directory is under the thoughts file's name, so nothing can open it: the error's sentence says so.
    kept.mkdir()
    event = changed("A line more.")
    assert event == unread | {"html": render.render_markdown(note), "said": f"[Errno 21] Is a directory: '{kept}'"}
    # A file av did not write is refused, and the refusal's sentence is in the same place.
    kept.rmdir()
    kept.write_text("{}")
    event = changed("And a last line.")
    assert event.pop("said").startswith("launch.md.riddle.json is not a file av wrote (")
    assert event == unread | {"html": render.render_markdown(note)}


def test_a_doc_event_never_brings_older_thoughts(note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    look()  # the watch has seen the note as it is
    resolved = thought(1, SHOWN, "8", "resolved", riddles(ASKS)) | {"here": True, "waiting": False}

    # My press has the lock and has written nothing yet when the watch sees that the note changed. The watch is
    # given time to send its event, which it must not: that event would hold the thought as it was before.
    rewrite(note, NOTE + "\nA line more.\n")
    with held(monkeypatch, acts, "press", look):
        assert asked(signed, "POST", "thought", PRESS)[0] == 200
    rev = stored(note)[1]
    # The event of a doc names the thoughts' revision `thoughtsRev`: its `rev` is for the note's own.
    doc = {"html": render.render_markdown(note), "layout": "riddle", "thoughts": [resolved], "thoughtsRev": rev}
    assert sent(told) == [("thoughts", {"thoughts": [resolved], "rev": rev}), ("doc", doc)]

    # The other way round: the watch has built its event, with the thought resolved, and has not sent it when I
    # reopen the thought. The press is given time to end, which it must not: its event would be sent first, and
    # the page would be left with the thought resolved.
    rewrite(note, NOTE + "\nA line more.\n\nAnd a last one.\n")
    reopen = partial(asked, signed, "POST", "thought", {"id": 1, "act": "reopen"})
    with held(monkeypatch, deliver, "publish", reopen, when=sends("doc")):
        look()
    states = [(name, [one["state"] for one in event["thoughts"]]) for name, event in sent(told)]
    assert states == [("doc", ["resolved"]), ("thoughts", ["open"])]


WRITES = {"thought": PRESS, "turn": TURN}


@pytest.mark.parametrize(
    ("first", "second", "after_the_first"),
    [
        pytest.param("thought", "turn", ["resolved"], id="press-then-turn"),
        pytest.param("turn", "thought", ["open", "open", "open"], id="turn-then-press"),
    ],
)
def test_a_pages_write_tells_before_the_next_starts(first, second, after_the_first, note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})  # thought 1, which the press resolves

    # The first write is in the file and its event is not sent yet. The second is posted now and given time to
    # end, which it must not: the page would be sent both writes, and then the first one alone.
    next_write = partial(asked, signed, "POST", second, WRITES[second])
    with held(monkeypatch, deliver, "publish", next_write, when=sends("thoughts")):
        assert asked(signed, "POST", first, WRITES[first])[0] == 200

    states = [[one["state"] for one in event["thoughts"]] for name, event in sent(told) if name == "thoughts"]
    assert states == [after_the_first, ["resolved", "open", "open"]]
