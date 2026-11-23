"""What a save answers when its publish fails, and when `publish` (routes/doc_edit.py) sends a
page a `doc` event again: after a render that never settled, and for a doc that has no revision. The real
listeners, real files under tmp_path and the real queue of a page's events, as in doc_edit_routes_test.py, whose
helpers these are. Not marked pure: a publish renders the doc, which starts cmark-gfm."""

import os
import queue
from pathlib import Path

import pytest
from avlib import deliver, render
from avlib.routes import doc_edit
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
    renderers = {"cannot start": (empty, "cmark-gfm not found"), "exits non-zero": (failing, "CalledProcessError")}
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

