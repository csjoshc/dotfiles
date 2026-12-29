"""The `doc` event of a riddle note and the lock a page's writes share with it (routes/riddle.py): thoughts that
cannot be read do not hold the text back, a `doc` event never brings thoughts older than the page has, a plain
doc's event waits for no write, and a page's write tells its pages before the next write starts. The requests
are sent as a page's own shell sends them to the in-process listeners (`servers`, in tests/av/conftest.py), and
the watch is the server's own, one look at a time. The acts render with the real cmark-gfm and write files
under tmp_path, so these are not pure."""

import queue
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from functools import partial
from typing import Any

import pytest
from avlib import deliver, render, threads
from avlib.riddle import acts
from avlib.routes import riddle
from riddle_acts_support import ASKS, SHOWN, riddles, stored
from riddle_browser_support import NOTE
from riddle_routes_test import PRESS, TURN, asked, look, rewrite
from riddle_thoughts_support import thought
from routes_api_app_test import listed_as_pending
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
    within: float = 0.3,
) -> Iterator[None]:
    """From here on, the first call of `owner.name` that `when` takes is held: `meanwhile` is started on a thread
    of its own and given `within` seconds to end, and then the call goes on. The block's end waits for
    `meanwhile` and raises what it raised.

    A test holds a call that is made under the lock of the writes. A `meanwhile` that must wait for that lock
    cannot end in the time it is given, however long that is, so a third of a second will do. One that must not
    wait is given more than it takes under any load: the call goes on as soon as it has ended."""
    real = getattr(owner, name)
    started: list[Future] = []
    with ThreadPoolExecutor(max_workers=1) as another:

        def holds(*args: Any) -> Any:
            if when(*args):
                patch.setattr(owner, name, real)
                started.append(another.submit(meanwhile))
                wait(started, timeout=within)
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
    # A directory is under the thoughts file's name, so nothing can open it: the sentence says so, and names
    # the file by its name alone.
    kept.mkdir()
    event = changed("A line more.")
    said = "launch.md.riddle.json cannot be read: Is a directory"
    assert event == unread | {"html": render.render_markdown(note), "said": said, "kind": "system"}
    # A file av did not write is refused, and the refusal's sentence and kind are in the same place.
    kept.rmdir()
    kept.write_text("{}")
    event = changed("And a last line.")
    assert event.pop("said").startswith("launch.md.riddle.json is not a file av wrote (")
    assert event.pop("kind") == "foreign"
    assert event == unread | {"html": render.render_markdown(note)}


def test_a_doc_event_never_brings_older_thoughts(note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    look()  # the watch has seen the note as it is
    resolved = thought(1, SHOWN, "10", "resolved", riddles(ASKS)) | {"here": True, "waiting": False}

    # My press has written nothing yet when the watch sees that the note changed. The watch's event holds the
    # thought as it is, which is what the page has, and the press's event follows it.
    before = stored(note)[1]
    opened = thought(1, SHOWN, "10", "open", riddles(ASKS)) | {"here": True, "waiting": False}
    rewrite(note, NOTE + "\nA line more.\n")
    with held(monkeypatch, acts, "press", look, within=10):
        assert asked(signed, "POST", "thought", PRESS)[0] == 200
    rev = stored(note)[1]
    # The event of a doc names the thoughts' revision `thoughtsRev`: its `rev` is for the note's own.
    doc = {"html": render.render_markdown(note), "layout": "riddle", "thoughts": [opened], "thoughtsRev": before}
    assert sent(told) == [("doc", doc), ("thoughts", {"thoughts": [resolved], "rev": rev})]

    # A reopen is written and told after the watch built the doc's event and before it is sent: that event
    # holds the thought resolved, and is built again, so the page is not left with it resolved.
    rewrite(note, NOTE + "\nA line more.\n\nOne more.\n")
    build, reopened = riddle.doc_event, list[Any]()

    def built(path: Any, raw: bytes) -> dict[str, Any]:
        event = build(path, raw)
        if not reopened:
            reopened.append(asked(signed, "POST", "thought", {"id": 1, "act": "reopen"}))
        return event

    monkeypatch.setattr(riddle, "doc_event", built)
    look()
    monkeypatch.setattr(riddle, "doc_event", build)
    states = [(name, [one["state"] for one in event["thoughts"]]) for name, event in sent(told)]
    assert states == [("thoughts", ["open"]), ("doc", ["open"])]
    assert asked(signed, "POST", "thought", PRESS)[0] == 200
    sent(told)

    # The other way round: the watch has built its event, with the thought resolved, and has not sent it when I
    # reopen the thought. The press is given time to end, which it must not: its event would be sent first, and
    # the page would be left with the thought resolved.
    rewrite(note, NOTE + "\nA line more.\n\nAnd a last one.\n")
    reopen = partial(asked, signed, "POST", "thought", {"id": 1, "act": "reopen"})
    with held(monkeypatch, deliver, "publish", reopen, when=sends("doc")):
        look()
    states = [(name, [one["state"] for one in event["thoughts"]]) for name, event in sent(told)]
    assert states == [("doc", ["resolved"]), ("thoughts", ["open"])]



def test_a_plain_docs_event_waits_for_no_write(servers, note, its_page, tmp_path, monkeypatch):
    signed, _ = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    plain = tmp_path / "plain.md"
    plain.write_text("# Search rewrite\n")
    beside = show(servers, plain)["id"]
    look()  # the watch has seen both files as they are
    # Each event in the order it was sent, with the page it was sent to.
    order: list[tuple[str, str]] = []
    publish = deliver.publish

    def noted(page: str, name: str, data: dict[str, Any]) -> None:
        order.append((name, page))
        publish(page, name, data)

    monkeypatch.setattr(deliver, "publish", noted)

    # My press on the note is written and its event is not sent yet, so the press has the lock, when the watch
    # sees that the plain doc changed. That doc's event brings no thoughts, and is sent while the press waits.
    rewrite(plain, "# Search rewrite\n\nNow with a paragraph.\n")
    with held(monkeypatch, deliver, "publish", look, when=sends("thoughts"), within=10):
        assert asked(signed, "POST", "thought", PRESS)[0] == 200
    assert order == [("doc", beside), ("thoughts", signed)]

    # The note's own event still waits for a write: it brings the thoughts.
    del order[:]
    rewrite(note, NOTE + "\nA line more.\n")
    with held(monkeypatch, deliver, "publish", look, when=sends("thoughts")):
        assert asked(signed, "POST", "thought", {"id": 1, "act": "reopen"})[0] == 200
    assert order == [("thoughts", signed), ("doc", signed)]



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



@pytest.mark.parametrize("route", ["doc", "thoughts"])
def test_a_save_during_render_does_not_mix_note_versions(route, note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    look()
    rewrite(note, NOTE + "\nOne more paragraph.\n")
    original = render.render_bytes

    def rendering(raw):
        rewrite(note, "# A different plain note\n")
        return original(raw)

    monkeypatch.setattr(render, "render_bytes", rendering)
    if route == "doc":
        look()
        [(_, data)] = sent(told)
        assert "latency" in data["html"]
    else:
        _, data = asked(signed, "GET", route)
    assert data["layout"] == "riddle" and data["thoughts"][0]["here"]



def test_another_note_can_write_while_a_turn_waits_for_delivery(servers, note, its_page, tmp_path, monkeypatch):
    signed, _ = its_page
    other = tmp_path / "other.md"
    other.write_text(NOTE)
    acts.say(other, {"text": ASKS})
    beside = show(servers, other)["id"]
    order: list[str] = []

    def press():
        assert asked(beside, "POST", "thought", PRESS)[1]["ok"]
        order.append("other note saved")

    with held(monkeypatch, deliver, "try_flush", press, within=2):
        assert asked(signed, "POST", "turn", TURN)[1]["ok"]
        order.append("turn returned")
    assert order == ["other note saved", "turn returned"]



def test_a_slow_render_holds_no_other_write_of_the_note(note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})  # thought 1, which the press resolves
    order: list[str] = []

    def press():
        assert asked(signed, "POST", "thought", PRESS)[1]["ok"]
        order.append("pressed")

    # The agent's say is rendering the note when the owner presses: the press does not wait for that render.
    with held(monkeypatch, render, "render_bytes", press, within=10):
        assert riddle.thought({"path": str(note), "act": "say", "answer": {"text": ASKS}})["ok"]
        order.append("said")
    assert order == ["pressed", "said"]
    # Each write told the page, and the last thoughts it was sent are the file's.
    events = [event for name, event in sent(told) if name == "thoughts"]
    assert [one["state"] for one in events[-1]["thoughts"]] == ["resolved", "open"]
    assert events[-1]["rev"] == stored(note)[1]



def test_a_turn_holds_no_other_write_of_its_note_while_it_is_delivered(note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    order: list[str] = []

    def press():
        assert asked(signed, "POST", "thought", PRESS)[1]["ok"]
        order.append("pressed")

    with held(monkeypatch, deliver, "try_flush", press, within=10):
        assert asked(signed, "POST", "turn", TURN)[1]["ok"]
        order.append("turn returned")
    assert order == ["pressed", "turn returned"]
    events = [event for name, event in sent(told) if name == "thoughts"]
    assert events[-1]["rev"] == stored(note)[1]



def test_a_write_told_after_a_newer_one_is_not_sent(note, its_page, monkeypatch):
    signed, told = its_page
    acts.say(note, {"text": ASKS, "quote": SHOWN})

    # The press is written and its event not built yet when a reopen is written and told whole. The press's
    # event would bring the page the thought as it was before the reopen, so it is not sent.
    reopen = partial(asked, signed, "POST", "thought", {"id": 1, "act": "reopen"})
    with held(monkeypatch, riddle.riddle_sent, "sent", reopen, within=10):
        assert asked(signed, "POST", "thought", PRESS)[1]["ok"]
    states = [[one["state"] for one in event["thoughts"]] for name, event in sent(told) if name == "thoughts"]
    assert states == [["open"]]



def test_a_page_opened_under_another_spelling_while_a_say_is_under_way_is_told_it(servers, note, its_page, monkeypatch):
    other = note.with_name(note.name.upper())
    if not other.exists():
        pytest.skip(f"this volume tells case apart: {note.name} and {other.name} are two notes on it")
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    opened: list[queue.Queue] = []

    def opens():
        opened.append(deliver.subscribe(show(servers, other)["id"]))

    # The agent's say is rendering the note when the owner opens it under another spelling: that page was made
    # before the write, so the write's event is the one that brings it the new thought.
    with held(monkeypatch, render, "render_bytes", opens, within=10):
        assert riddle.thought({"path": str(note), "act": "say", "answer": {"text": ASKS}})["ok"]
    [(name, event)] = sent(opened[0])
    assert (name, event["rev"]) == ("thoughts", stored(note)[1])



def test_pending_cannot_clear_the_wait_between_a_turn_and_its_journal_entry(note, its_page, servers, monkeypatch):
    signed, _ = its_page
    seen = []

    def read_pending():
        seen.extend(listed_as_pending(servers, path=str(note)))

    with held(monkeypatch, threads.Thread, "add_request", read_pending):
        assert asked(signed, "POST", "turn", TURN)[0] == 200

    assert [request["id"] for request in seen] == [call["id"] for call in TURN["calls"]]
    assert all(thought["waiting"] for thought in acts.show(note)["thoughts"])
