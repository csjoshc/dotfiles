"""What an open doc page is sent when a save lands, when the file on disk wins over the page's text, and
when a write from outside reaches it (routes/doc_edit.py): the `doc` event with text, revision and render
together, and no second event for unchanged bytes. The real listeners, real files under tmp_path and the
real queue of a page's events, as in doc_edit_routes_test.py, whose helpers these are. Not marked pure: a
save and a publish render the doc, which starts cmark-gfm."""

import os
import queue
from pathlib import Path

import pytest
from avlib import deliver, render
from avlib.routes import doc_edit
from doc_edit_routes_test import LANDED, WRITTEN, a_doc, a_save, drew, elements, event_of, rev, save, sent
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


def test_markup_and_script_links_in_saved_text_are_not_live_in_the_render_a_page_is_sent(servers, tmp_path, events):
    signed = open_page(a_doc(tmp_path / "work"))
    waiting = events(signed)
    hostile = "\n".join(
        [
            "<script>alert(1)</script>",
            "",
            "<img src=x onerror=alert(1)> beside words",
            "",
            '<div onclick="alert(1)">',
            "a raw block",
            "</div>",
            "",
            "[run](javascript:alert(1)) and [load](data:text/html,<script>alert(1)</script>)",
        ]
    )
    assert save(signed, {**a_save(drew(signed)), "text": hostile})[1]["ok"] is True
    [(event, told)] = sent(waiting)
    assert event == "doc" and told["text"] == f"# Plan\n\n{hostile}\n\nTwo.\n"
    found = elements(told["html"])
    # The heading, the words beside the image, the two links in their paragraph, and the last paragraph:
    # no script, no img and no div among them.
    assert [tag for tag, _ in found] == ["h1", "p", "p", "a", "a", "p"]
    assert {name for _, attrs in found for name in attrs} == {"data-sourcepos", "href"}
    assert [attrs["href"] for tag, attrs in found if tag == "a"] == ["", ""]



def test_a_save_reaches_the_file_and_then_every_open_page_of_it_once(servers, tmp_path, events):
    doc = a_doc(tmp_path / "work")
    one, two = open_page(doc), open_page(doc)
    open_pages = [events(one), events(two)]
    assert save(one, a_save(drew(one))) == LANDED
    assert doc.read_bytes() == WRITTEN
    for waiting in open_pages:
        [(event, told)] = sent(waiting)
        assert (event, told["text"], told["rev"]) == ("doc", WRITTEN.decode(), rev(WRITTEN))

    # The watcher sees the file's new time at its next pass, and publishes to each page as well.
    for signed in (one, two):
        doc_edit.publish(signed.partition(".")[0], doc)
    assert [sent(waiting) for waiting in open_pages] == [[], []]



def test_a_save_checked_against_a_file_an_agent_just_wrote_is_refused_and_the_page_is_sent_that_file(
    servers, tmp_path, events
):
    doc = a_doc(tmp_path / "work")
    signed = open_page(doc)
    waiting = events(signed)
    body = {**a_save(drew(signed)), "text": "One, as I have it."}
    agents = b"# Plan\n\nOne, as the agent has it.\n\nTwo.\n"
    doc.write_bytes(agents)
    assert save(signed, body) == (400, {"done": False, "changed": True, "said": "the lines changed on disk"})
    assert doc.read_bytes() == agents
    [(event, told)] = sent(waiting)
    assert (event, told["text"], told["rev"]) == ("doc", agents.decode(), rev(agents))



def test_a_write_from_outside_reaches_an_open_page_with_text_revision_and_render_together(
    servers, tmp_path, events, monkeypatch
):
    doc = a_doc(tmp_path / "work")
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]
    doc.write_text(event_of("First")["text"])
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]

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

    # One write lands during the render: the page is sent the later file whole, not the render of one
    # file with the text of the next.
    still_to_write[:] = ["Second"]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("Second"))]

    # A write at every render is not waited out: after three renders the page is sent the last of them,
    # with the text and the revision read after it.
    still_to_write[:] = ["Third", "Fourth", "Fifth", "Sixth", "Seventh"]
    doc_edit.publish(page_id, doc)
    late = {**event_of("Fifth"), "html": event_of("Fourth")["html"]}
    assert sent(waiting) == [("doc", late)]



def test_a_file_whose_time_changes_and_whose_bytes_do_not_sends_no_second_event(servers, tmp_path, events):
    doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
    signed = open_page(doc)
    waiting, page_id = events(signed), signed.partition(".")[0]
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("First"))]

    os.utime(doc, (1_600_000_000, 1_600_000_000))
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == []

    # Changed bytes are sent again.
    doc.write_text(event_of("Second")["text"])
    doc_edit.publish(page_id, doc)
    assert sent(waiting) == [("doc", event_of("Second"))]



def test_page_ids_and_save_answers_are_kept_bounded(monkeypatch):
    """A page id and a save's id outlive the page in a long run: both maps are kept bounded, and the
    pages av still serves keep their place first."""
    monkeypatch.setattr(doc_edit, "_PAGES_KEPT", 2)
    monkeypatch.setattr(doc_edit, "_FILES_KEPT", 1)
    page_ids = {"p1": 1, "p2": 2, "gone": 3}
    doc_edit._trim(page_ids, 2, {"p1", "p2"})  # the page av no longer serves goes first
    assert page_ids == {"p1": 1, "p2": 2}
    page_ids = {"a": 1, "b": 2, "c": 3}
    doc_edit._trim(page_ids, 2, {"a", "b", "c"})  # all served: the oldest goes, so the map stays bounded
    assert page_ids == {"b": 2, "c": 3}
    doc_edit._SAVED.clear()
    doc_edit._keep(Path("/tmp/one.md"), "s1", {"ok": True})
    doc_edit._keep(Path("/tmp/two.md"), "s2", {"ok": True})
    assert set(doc_edit._SAVED) == {Path("/tmp/two.md")}
