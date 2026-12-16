"""What a save answers when its publish fails, and when `publish` (routes/doc_edit.py) sends a
page a `doc` event again: after a render that never settled, and for a doc that has no revision. The real
listeners, real files under tmp_path and the real queue of a page's events, as in doc_edit_routes_test.py, whose
helpers these are. Not marked pure: a publish renders the doc, which starts cmark-gfm."""

import os
import queue
import threading
from pathlib import Path

import pytest
from avlib import deliver, render
from avlib.routes import doc_edit, riddle
from doc_edit_routes_test import LANDED, PLAN, WRITTEN, a_doc, a_save, event_of, rev, save, sent
from opened import open_page


@pytest.fixture()
def events():
    """listen(signed): the queue of one open page, as its event stream takes it (deliver.subscribe). What a
    publish puts there is what that page is sent."""
    open_pages: list[tuple[str, queue.Queue]] = []

    def listen(signed: str) -> queue.Queue:
        open_pages.append((signed, deliver.subscribe(signed)))
        return open_pages[-1][1]

    yield listen
    for signed, waiting in open_pages:
        deliver.unsubscribe(signed, waiting)


def test_a_save_that_landed_is_answered_whatever_the_publish_does(servers, tmp_path, events, monkeypatch, capsys):
    # A renderer that exits non-zero, and a folder that holds none: with either as the whole PATH the doc
    # has no render.
    failing, empty = tmp_path / "failing", tmp_path / "empty"
    for folder in (failing, empty):
        folder.mkdir()
    (failing / "cmark-gfm").write_text("#!/bin/sh\nexit 1\n")
    (failing / "cmark-gfm").chmod(0o755)
    working = os.environ["PATH"]
    renderers = {"cannot start": (empty, "cmark-gfm not found"), "exits non-zero": (failing, "cmark-gfm exited 1")}
    for what, (path, error) in renderers.items():
        doc = a_doc(tmp_path / what)
        signed = open_page(doc)
        waiting = events(signed)
        monkeypatch.setenv("PATH", str(path))
        assert save(signed, a_save(rev(PLAN))) == LANDED, what
        assert doc.read_bytes() == WRITTEN, what
        assert sent(waiting) == [], what
        # The error is the server's to log, in a line that names the doc.
        [said] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("av: ")]
        assert str(doc) in said and error in said, what

        # The watcher sees the file's new time at its next pass, and the renderer works again.
        monkeypatch.setenv("PATH", working)
        doc_edit.publish(signed.partition(".")[0], doc)
        [(event, told)] = sent(waiting)
        assert (event, told["text"], told["rev"]) == ("doc", WRITTEN.decode(), rev(WRITTEN)), what


def test_a_render_that_could_not_settle_is_made_again(servers, tmp_path, events, monkeypatch):
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]

    # A writer that writes the next text while the doc is rendered, as an agent that is still writing does.
    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints, which it
    # still prints here.
    render_markdown = render.render_markdown
    still_to_write: list[str] = []

    def written_during(path: Path) -> str:
        html = render_markdown(path)
        if still_to_write:
            path.write_text(event_of(still_to_write.pop(0))["text"])
        return html

    monkeypatch.setattr(render, "render_markdown", written_during)

    # A write at every render: publish gives up at "Fourth", with the render of an earlier text.
    still_to_write[:] = ["Second", "Third", "Fourth"]
    doc_edit.publish(page_id, doc)
    assert still_to_write == []
    [(_, gave_up)] = sent(waiting)
    assert gave_up["html"] != event_of("Fourth")["html"]
    # The file is quiet at the next pass: the page is sent it whole, once.
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("Fourth"))]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == []

    # The writes end at the text the page was last sent whole. What it shows since is another render beside
    # that text, so it is sent the file whole again.
    still_to_write[:] = ["Fifth", "Sixth", "Fourth"]
    doc_edit.publish(page_id, doc)
    assert still_to_write == []
    [(_, gave_up)] = sent(waiting)
    assert gave_up["html"] != event_of("Fourth")["html"]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("Fourth"))]



def test_a_doc_with_no_revision_still_updates(servers, tmp_path, events):
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]

    # The doc becomes a link, and the file it names changes twice. The watcher publishes after each change.
    named = a_doc(tmp_path / "elsewhere", event_of("Second")["text"].encode())
    doc.unlink()
    doc.symlink_to(named)
    doc_edit.publish(page_id, doc)
    for word in ("Third", "Fourth"):
        named.write_text(event_of(word)["text"])
        doc_edit.publish(page_id, doc)
    # Each change is drawn, with no text to edit and no revision.
    linked = [("doc", event_of(word)["html"], None, "") for word in ("Second", "Third", "Fourth")]
    assert [(event, told["html"], told["text"], told["rev"]) for event, told in sent(waiting)] == linked

    # A file again, with the bytes the page was last sent a revision of: it shows the link's file, so it is sent.
    doc.unlink()
    doc.write_text(event_of("First")["text"])
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]



def test_a_slow_render_of_one_doc_does_not_block_saving_another_doc(servers, tmp_path, events, monkeypatch):
    doc_a = a_doc(tmp_path / "a")
    doc_b = a_doc(tmp_path / "b")
    signed_a, signed_b = open_page(doc_a), open_page(doc_b)
    waiting_a, waiting_b = events(signed_a), events(signed_b)
    page_a = signed_a.partition(".")[0]

    real_render = render.render_markdown
    entered, release = threading.Event(), threading.Event()

    def slow_a(path: Path) -> str:
        if path == doc_a:
            entered.set()
            assert release.wait(5), "test timed out waiting to release doc_a"
        return real_render(path)

    monkeypatch.setattr(render, "render_markdown", slow_a)

    publish_errors: list[BaseException] = []

    def publish_a() -> None:
        try:
            doc_edit.publish(page_a, doc_a)
        except BaseException as exc:
            publish_errors.append(exc)

    t_a = threading.Thread(target=publish_a)
    t_b: threading.Thread | None = None
    t_a.start()
    try:
        assert entered.wait(5), "doc_a did not start rendering"
        saved_b: list[tuple[int, object]] = []
        t_b = threading.Thread(target=lambda: saved_b.append(save(signed_b, a_save(rev(PLAN)))))
        t_b.start()
        t_b.join(2)
        assert not t_b.is_alive(), "saving doc_b blocked on doc_a's slow render"
        assert saved_b == [LANDED]
        [(event, told)] = sent(waiting_b)
        assert (event, told["text"], told["rev"]) == ("doc", WRITTEN.decode(), rev(WRITTEN))
    finally:
        release.set()
        t_a.join(5)
        if t_b is not None:
            t_b.join(5)
    assert publish_errors == []
    assert sent(waiting_a) != []



def test_a_stale_render_finishing_after_a_newer_publish_does_not_overwrite_it(servers, tmp_path, events, monkeypatch):
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]

    real_drawn = doc_edit.drawn
    entered, release = threading.Event(), threading.Event()
    calls = 0

    def slow_first(path: Path) -> tuple[dict, str]:
        nonlocal calls
        calls += 1
        result = real_drawn(path)
        if calls == 1:
            entered.set()
            assert release.wait(5), "test timed out waiting to release first render"
        return result

    monkeypatch.setattr(doc_edit, "drawn", slow_first)

    errors: list[BaseException] = []

    def publish_first() -> None:
        try:
            doc_edit.publish(page_id, doc)
        except BaseException as exc:
            errors.append(exc)

    t = threading.Thread(target=publish_first)
    t2: threading.Thread | None = None
    t.start()
    try:
        assert entered.wait(5), "first render did not finish drawn()"
        doc.write_text(event_of("Second")["text"])
        t2 = threading.Thread(target=lambda: doc_edit.publish(page_id, doc))
        t2.start()
        t2.join(2)
        assert not t2.is_alive(), "second publish blocked on first"
        assert sent(waiting) == [("doc", event_of("Second"))]
    finally:
        release.set()
        t.join(5)
        if t2 is not None:
            t2.join(5)
    assert errors == []
    assert sent(waiting) == []



def test_a_save_with_multiple_open_pages_renders_once(servers, tmp_path, events, monkeypatch):
    doc = a_doc(tmp_path / "work")
    one, two = open_page(doc), open_page(doc)
    waiting_one, waiting_two = events(one), events(two)

    real_render = render.render_markdown
    renders = 0

    def counted(path: Path) -> str:
        nonlocal renders
        renders += 1
        return real_render(path)

    monkeypatch.setattr(render, "render_markdown", counted)
    assert save(one, a_save(rev(PLAN))) == LANDED
    assert renders == 1
    for waiting in (waiting_one, waiting_two):
        [(event, told)] = sent(waiting)
        assert (event, told["text"], told["rev"]) == ("doc", WRITTEN.decode(), rev(WRITTEN))



def test_a_stale_render_does_not_overwrite_a_deduped_revert(servers, tmp_path, events, monkeypatch):
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]

    real_drawn = doc_edit.drawn
    entered, release = threading.Event(), threading.Event()
    calls = 0

    def slow_second(path: Path) -> tuple[dict, str]:
        nonlocal calls
        calls += 1
        result = real_drawn(path)
        if calls == 1:
            entered.set()
            assert release.wait(5), "test timed out waiting to release stale render"
        return result

    monkeypatch.setattr(doc_edit, "drawn", slow_second)

    errors: list[BaseException] = []

    def publish_stale() -> None:
        try:
            doc_edit.publish(page_id, doc)
        except BaseException as exc:
            errors.append(exc)

    doc.write_text(event_of("Second")["text"])
    t = threading.Thread(target=publish_stale)
    t.start()
    try:
        assert entered.wait(5), "stale render did not finish drawn()"
        doc.write_text(event_of("First")["text"])
        doc_edit.publish(page_id, doc)
        assert sent(waiting) == []
    finally:
        release.set()
        t.join(5)
    assert errors == []
    assert sent(waiting) == []



def test_a_replay_send_is_not_marked_sent_so_the_live_publish_of_that_revision_still_sends(servers, tmp_path, events):
    """A replay is sent on every stream connect, and a first-connect page drops it by design
    (shell.js gates `replay` on a dropped stream): marking it sent would dedupe away the watcher's
    live publish of the revision it rendered, leaving the served text stale. The replay therefore
    publishes without recording `_SENT`; a live publish after it still sends, and a second replay
    re-sends idempotently."""
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]

    # The served revision, sent live once: `_SENT` holds it.
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]
    assert doc_edit._SENT.get(page_id) == rev(event_of("First")["text"].encode())

    # The file moves to a second revision before the stream's replay renders it, as an edit during
    # the page load does: the replay carries the new text, marked, and records nothing as sent.
    doc.write_text(event_of("Second")["text"])
    doc_edit.replay(page_id, str(doc))
    [(event, told)] = sent(waiting)
    assert (event, told["text"], told.get("replay")) == ("doc", event_of("Second")["text"], True)
    assert doc_edit._SENT.get(page_id) == rev(event_of("First")["text"].encode())

    # A second replay re-sends the same render: a replay is not deduped by `_SENT` either way.
    doc_edit.replay(page_id, str(doc))
    [(event, told)] = sent(waiting)
    assert (event, told["text"], told.get("replay")) == ("doc", event_of("Second")["text"], True)
    assert doc_edit._SENT.get(page_id) == rev(event_of("First")["text"].encode())

    # The watcher's live publish of that revision is not deduped away, and now marks it sent.
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("Second"))]
    assert doc_edit._SENT.get(page_id) == rev(event_of("Second")["text"].encode())
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == []


def test_a_riddle_replay_send_leaves_no_sent_mark_either(servers, tmp_path, events):
    """The riddle branch is immune by construction (`_deliver_riddle` pops `_SENT`): a replay there
    still sends marked, and the live publish after it sends again."""
    riddle_text = "---\nriddle: true\n---\n# Riddle\n"
    doc = a_doc(tmp_path / "work", riddle_text.encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]

    doc_edit.publish(page_id, doc)
    assert [event for event, _ in sent(waiting)] == ["doc"]

    doc.write_text("---\nriddle: true\n---\n# Riddle\n\nSecond.\n")
    doc_edit.replay(page_id, str(doc))
    [(event, told)] = sent(waiting)
    assert event == "doc" and told.get("replay") is True and "Second." in told["html"]
    assert page_id not in doc_edit._SENT

    doc_edit.publish(page_id, doc)
    [(event, told)] = sent(waiting)
    assert event == "doc" and "replay" not in told and "Second." in told["html"]


def test_a_stale_riddle_publish_does_not_overwrite_a_newer_publish(servers, tmp_path, events, monkeypatch):
    riddle_text = "---\nriddle: true\n---\n# Riddle\n"
    doc = a_doc(tmp_path / "work", riddle_text.encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]

    real_doc_event = riddle.doc_event
    entered, release = threading.Event(), threading.Event()
    calls = 0

    def slow_first(path: Path, raw: bytes) -> dict:
        nonlocal calls
        calls += 1
        result = real_doc_event(path, raw)
        if calls == 1:
            entered.set()
            assert release.wait(5), "test timed out waiting to release stale riddle render"
        return result

    monkeypatch.setattr(riddle, "doc_event", slow_first)

    errors: list[BaseException] = []

    def publish_riddle() -> None:
        try:
            doc_edit.publish(page_id, doc)
        except BaseException as exc:
            errors.append(exc)

    t = threading.Thread(target=publish_riddle)
    t.start()
    try:
        assert entered.wait(5), "riddle render did not finish doc_event()"
        doc.write_text(event_of("Second")["text"])
        doc_edit.publish(page_id, doc)
        assert sent(waiting) == [("doc", event_of("Second"))]
    finally:
        release.set()
        t.join(5)
    assert errors == []
    assert sent(waiting) == []

