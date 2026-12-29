"""The riddle page when the server, the network or the browser's storage fails it, each a whole journey in a
real Chrome against a real server: what the owner reads, that no draft or thought is lost, that nothing is
filed twice, and that the page is itself again once the cause is gone."""


import json
import os

import pytest
from avlib.riddle import acts
from browser_support import api_post, wait_for
from riddle_browser_support import AGENT_BROWSER, DRAWING
from unhappy_support import (
    ADD,
    BINARY,
    CARD,
    FIELD,
    HEARS,
    HOLD_ANSWER,
    INDEX,
    LOSE_ANSWER,
    NOT_BUILT,
    P50,
    SEND,
    SHOWN,
    STORE,
    UNANSWERED,
    WATCH_POSTS,
    add,
    asked,
    call,
    cards,
    each,
    elsewhere,
    filed,
    gen,
    held,
    line,
    listed,
    mark_document,
    opened,
    press,
    reload,
    reloaded,
    select,
    sent,
    stopped,
    thrown,
    typed,
)

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

KEPT_TEXT = 'JSON.parse(localStorage.getItem(riddlePage["key"]) ?? "{}").text'
IDS = "drafts.map((draft) => draft.id)"


def test_a_server_that_stops_keeps_the_drafts_and_once_it_is_back_send_files_each_once(riddle):
    opened(riddle)
    add(riddle, "Is the beta's traffic like production's?")
    riddle.page("fill", FIELD, "Who decides on Friday?")
    mark_document(riddle)
    stopped(riddle.server)

    riddle.page("click", SEND)
    riddle.wait(f'{STORE}.alert !== ""', "the page to say no answer came")
    assert line(riddle, "alert") == UNANSWERED
    # What was typed went into the turn, so it waits as a draft beside the other one.
    drafts = ["Chat Is the beta's traffic like production's?", "Chat Who decides on Friday?"]
    assert listed(riddle) == drafts and typed(riddle) == ""
    assert each(riddle, SEND, "[part.textContent, part.disabled]") == [["Send 2", False]]
    ids = held(riddle, IDS)
    riddle.page("fill", FIELD, "Still being typed")
    riddle.wait(f'{KEPT_TEXT} === "Still being typed"', "the typed text to be kept")
    assert not riddle.kept.exists() and asked(riddle) == []

    before = gen(riddle)
    riddle.server.restart()
    riddle.wait(
        f"window.loadedBefore === true && {STORE}.gen > {before}",
        "the page to resync in place once the server is back, without loading again",
    )
    assert listed(riddle) == drafts and held(riddle, IDS) == ids
    # Nothing was filed while the server was away, so the drafts still wait and the alert to send
    # them again still stands: a page that resynced in place did not quietly forget its last send.
    assert typed(riddle) == "Still being typed" and line(riddle, "alert").startswith("No answer came.")
    riddle.page("click", SEND)
    sent(riddle, 3)
    texts = ["Is the beta's traffic like production's?", "Who decides on Friday?", "Still being typed"]
    assert [(by, text) for by, text, _, _ in filed(riddle)] == [("you", text) for text in texts]
    assert [request for _, _, request, _ in filed(riddle)][:2] == ids and len(asked(riddle)) == 3
    assert cards(riddle) == [[f"You: {text}"] for text in texts]
    assert listed(riddle) == [] and typed(riddle) == ""


def test_a_message_whose_answer_was_lost_on_its_way_back_shows_once_and_is_not_sent_again(riddle):
    opened(riddle)
    add(riddle, "Will this arrive?")
    ids = held(riddle, IDS)
    riddle.js(WATCH_POSTS)
    riddle.js(LOSE_ANSWER % '"/turn"')
    riddle.page("click", SEND)

    # The server took the turn, and the page hears of it over its stream: one card, and no draft left to send.
    riddle.wait(f"window.lost === 1 && !{STORE}.sending && {SHOWN} === 1", "the answer to be lost and the owner's message to show")
    assert cards(riddle) == [["You: Will this arrive?"]] and listed(riddle) == []
    assert filed(riddle) == [("you", "Will this arrive?", ids[0], "open")] and asked(riddle) == ids
    riddle.page("click", SEND)
    assert len(riddle.js("window.posts")) == 1, "Send has nothing to post"
    assert filed(riddle) == [("you", "Will this arrive?", ids[0], "open")] and riddle.js(SHOWN) == 1



def test_the_alert_of_a_lost_answer_goes_once_the_page_shows_the_message_was_filed(riddle):
    opened(riddle)
    add(riddle, "Will this arrive?")
    riddle.js(LOSE_ANSWER % '"/turn"')
    riddle.page("click", SEND)
    # The alert and the filed message come in either order, and the alert does not outlast the message.
    riddle.wait(f"window.lost === 1 && !{STORE}.sending && {SHOWN} === 1 && {STORE}.drafts.length === 0", "the answer to be lost and the filed message to show")
    assert line(riddle, "alert") == ""
    # Nothing is kept and nothing is left to send again: a second press says nothing either.
    riddle.page("click", SEND)
    assert line(riddle, "alert") == ""



def test_a_turn_sent_again_after_a_lost_answer_with_the_stream_down_files_nothing_twice(riddle):
    riddle.page("network", "route", "**/events", "--abort")
    opened(riddle, hears=False)
    add(riddle, "Will this arrive?")
    riddle.page("fill", FIELD, "And this one?")
    riddle.js(WATCH_POSTS)
    riddle.js(LOSE_ANSWER % '"/turn"')
    riddle.page("click", SEND)
    riddle.wait(f'{STORE}.alert !== ""', "the page to say no answer came")
    assert line(riddle, "alert") == UNANSWERED
    # Nothing told the page that the turn was filed: both drafts wait, and no card shows.
    assert listed(riddle) == ["Chat Will this arrive?", "Chat And this one?"] and riddle.js(SHOWN) == 0
    ids = held(riddle, IDS)
    once = [("you", "Will this arrive?", ids[0], "open"), ("you", "And this one?", ids[1], "open")]
    assert filed(riddle) == once

    riddle.page("click", SEND)
    sent(riddle, 2)
    posted = [[one["id"] for one in body["calls"]] for route, body in riddle.js("window.posts") if route == "turn"]
    assert posted == [ids, ids], "the second turn goes under the ids of the first"
    assert filed(riddle) == once and asked(riddle) == ids
    assert cards(riddle) == [["You: Will this arrive?"], ["You: And this one?"]]
    assert listed(riddle) == [] and line(riddle, "alert") == ""



def test_while_a_slow_answer_is_out_send_waits_and_the_field_is_still_the_owners(riddle):
    opened(riddle)
    riddle.js(WATCH_POSTS)
    riddle.js(HOLD_ANSWER % '"/turn"')
    add(riddle, "First")
    riddle.page("click", SEND)
    # The server took the turn and told the page over its stream: the message shows before its answer is in.
    riddle.wait(f"window.held === 1 && {SHOWN} === 1", "the turn to be posted and heard of")
    assert each(riddle, SEND, "[part.textContent, part.disabled, part.getAttribute('aria-busy')]") == [["Sending…", True, "true"]]
    assert listed(riddle) == [] and cards(riddle) == [["You: First"]]

    # A press on the button, and the keys that send, while the turn is out: neither posts a second one.
    riddle.page("fill", FIELD, "Typed while the turn was out")
    at = riddle.js(f'((box) => [box.left + box.width / 2, box.top + box.height / 2])(document.querySelector({json.dumps(SEND)}).getBoundingClientRect())')
    riddle.page("mouse", "move", *(str(round(part)) for part in at))
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")
    riddle.page("focus", FIELD)
    riddle.page("press", "Control+Enter")
    assert riddle.js("window.held") == 1 and len(riddle.js("window.posts")) == 1
    assert typed(riddle) == "Typed while the turn was out", "the keys that send took nothing from the field"
    riddle.page("click", ADD)
    assert listed(riddle) == ["Chat Typed while the turn was out"]

    riddle.js("(window.release(), true)")
    sent(riddle, 1)
    assert listed(riddle) == ["Chat Typed while the turn was out"]
    assert each(riddle, SEND, "[part.textContent, part.disabled]") == [["Send 1", False]]
    assert [text for _, text, _, _ in filed(riddle)] == ["First"]
    riddle.wait("JSON.parse(localStorage.getItem(riddlePage['key'])).drafts.length === 1", "the draft made meanwhile to be kept")
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert [text for _, text, _, _ in filed(riddle)] == ["First", "Typed while the turn was out"]
    assert len(asked(riddle)) == 2



def test_thoughts_that_cannot_be_read_on_load_are_said_in_the_margin_and_the_note_still_reads(riddle):
    riddle.say({"text": "By how much at p99?", "quote": P50})
    riddle.page("network", "route", "**/thoughts", "--abort")
    riddle.open()
    riddle.wait(f'{STORE}.said !== "" && {HEARS}', "the margin to say the thoughts were not read")
    assert line(riddle, "alert", "#rd-margin").startswith("No answer came.")
    assert BINARY in riddle.js('document.querySelector(".av-doc").innerText')
    assert riddle.js(SHOWN) == 0 and thrown(riddle) == []

    # What the agent says next reaches the page over its stream, with every thought of the note.
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    riddle.wait(f"{SHOWN} === 2", "both thoughts to show")
    assert cards(riddle) == [["riddle: By how much at p99?"], ["riddle: Only on a sorted list."]]
    assert line(riddle, "alert", "#rd-margin") == "" and held(riddle, "said") == ""

    # And a reload, once the read goes through, shows all of the page.
    riddle.page("network", "unroute")
    reload(riddle)
    riddle.wait(f"{SHOWN} === 2", "both cards to be drawn again")
    assert "Decide by Friday" in riddle.js('document.querySelector("#rd-setup").innerText')
    assert [text for _, text, _, _ in filed(riddle)] == ["By how much at p99?", "Only on a sorted list."]



def test_a_first_read_that_failed_is_made_again_so_the_setup_shows_without_a_reload(riddle):
    riddle.page("network", "route", "**/thoughts", "--abort")
    riddle.open()
    riddle.wait(f'{STORE}.said !== "" && {HEARS}', "the margin to say the thoughts were not read")
    riddle.page("network", "unroute")
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    riddle.wait(f"{SHOWN} === 1", "the thought to show")
    wait_for(lambda: riddle.js(f"{STORE}.setup !== null"), "the note's setup to be read", seconds=5)
    assert "Decide by Friday" in riddle.js('document.querySelector("#rd-setup").innerText')



def test_the_margin_of_thoughts_that_could_not_be_read_speaks_of_no_drafts_and_no_sending(riddle):
    riddle.page("network", "route", "**/thoughts", "--abort")
    riddle.open()
    riddle.wait(f'{STORE}.said !== "" && {HEARS}', "the margin to say the thoughts were not read")
    said = line(riddle, "alert", "#rd-margin")
    assert said and "drafts" not in said and "send again" not in said, said



def test_a_press_while_the_server_is_down_leaves_the_card_as_it_was_and_works_once_it_is_back(riddle):
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    opened(riddle)
    riddle.wait(f"{SHOWN} === 1", "the thought's card")
    stored = riddle.kept.read_bytes()
    mark_document(riddle)
    stopped(riddle.server)
    press(riddle, "Resolve")
    riddle.wait(f'{STORE}.alert !== ""', "the page to say no answer came")
    assert line(riddle, "alert").startswith("No answer came.")
    assert cards(riddle) == [["riddle: Only on a sorted list."]]
    assert each(riddle, f"{CARD} button", "[part.textContent, part.disabled]") == [[name, False] for name in ("open", "show", "Reply", "Resolve", "Dismiss")]
    assert riddle.kept.read_bytes() == stored

    before = gen(riddle)
    riddle.server.restart()
    riddle.wait(
        f"window.loadedBefore === true && {STORE}.gen > {before}",
        "the page to resync in place once the server is back, without loading again",
    )
    riddle.wait(f"{SHOWN} === 1", "the card still drawn")
    press(riddle, "Resolve")
    riddle.wait(f'document.querySelector("{CARD} .rd-states")?.textContent.includes("Resolved")', "the card to say it is resolved")
    assert riddle.stored()["thoughts"][0]["state"] == "resolved" and line(riddle, "alert") == ""



@pytest.mark.riddle_smoke
def test_stream_drop_resyncs_without_reload(riddle):
    """The stream drops and comes back: the page is sent its thoughts on connect and resyncs in place,
    with no load, so the keyboard stays where it was. A thought resolved while the stream was down
    reaches it too, which only the snapshot on connect can bring.
    (This case used to assert the opposite: that a returning stream loaded the page again.)"""
    riddle.say({"text": "By how much at p99?", "quote": P50, "sketch": {"kind": "flow", "steps": ["Measure", "Compare"]}})
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    riddle.say({"text": "Which Friday?"})
    riddle.say({"text": "It crosses two lists.", "quote": INDEX})
    opened(riddle)
    add(riddle, "This Friday.")
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert elsewhere(riddle, 2, "resolve")["ok"] and elsewhere(riddle, 4, "dismiss")["ok"]
    riddle.wait(f'{SHOWN} === 4 && !!document.querySelector("#rd-margin details")', "the page to hear both presses")
    seen = 'JSON.stringify([...document.querySelectorAll("#rd-margin .rd-card, #rd-margin details")].map((part) => part.innerText))'
    before = riddle.js(seen)
    assert "Resolved" in before and "1 dismissed" in before and "You: This Friday." in before
    # The flow sketch is read in the thread pane, not in the collapsed cell.
    riddle.js('(document.querySelector(\'#rd-margin .rd-card[data-thought="1"] .rd-cell-open\').click(), true)')
    riddle.wait('document.querySelector("#rd-thread-pane")?.innerText.includes("Measure")', "the sketch in the pane")
    riddle.js('(document.querySelector(\'#rd-thread-pane button[aria-label="Close thread"]\').click(), true)')
    riddle.page("focus", FIELD)
    mark_document(riddle)

    stopped(riddle.server)
    # With the stream down a thought is resolved in the file itself: no event can carry it, so the
    # page hears of it only from the thoughts it is sent when it connects again.
    assert acts.press(riddle.note, 1, "resolve")["thoughts"]
    riddle.server.restart()

    riddle.wait(
        f'window.loadedBefore === true && {STORE}.thoughts.find((one) => one.id === 1)?.state === "resolved"',
        "the page to resync from the snapshot, without loading again",
    )
    assert riddle.js("document.activeElement.id") == "rd-field", "the keyboard stayed where it was"



def test_a_note_edited_while_the_stream_is_down_is_drawn_again_on_reconnect_without_a_reload(riddle):
    """The note's text changes while the stream is down: on reconnect the page is sent the doc as it
    is now beside its thoughts, draws the new text in place, and its thought's mark stands on the
    passage the new text still holds. The watcher alone would not send it: a change first seen after
    a restart only records the file's time.
    (This case used to assert the opposite: that a returning stream loaded the page again.)"""
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    opened(riddle)
    riddle.wait(f"{SHOWN} === 1", "the thought's card")
    riddle.page("focus", FIELD)
    mark_document(riddle)

    stopped(riddle.server)
    edited = riddle.note.read_text().replace(
        "We could cache results per query or per user; I haven't decided.",
        "We could cache results per query or per user; deciding Friday.",
    )
    assert "deciding Friday" in edited
    riddle.note.write_text(edited)
    riddle.server.restart()

    riddle.wait(
        'window.loadedBefore === true && document.querySelector(".av-doc").innerText.includes("deciding Friday")'
        ' && document.querySelectorAll(\'.rd-mark[data-thought="1"]\').length > 0',
        "the new text to be drawn in place, with the thought's mark on it",
    )
    assert riddle.js("document.activeElement.id") == "rd-field", "the keyboard stayed where it was"
    assert riddle.js(SHOWN) == 1 and thrown(riddle) == []



def test_a_note_that_stops_being_a_riddle_while_the_stream_is_down_loads_plain_on_reconnect(riddle):
    """The note loses its riddle layout while the stream is down: the doc sent on reconnect names the
    plain layout, so the page loads again into the plain layout, as a live flip already does."""
    opened(riddle)
    mark_document(riddle)

    stopped(riddle.server)
    turned_plain = riddle.note.read_text().split("---\n", 2)[-1]
    assert not turned_plain.startswith("riddle:")
    riddle.note.write_text(turned_plain)
    riddle.server.restart()

    def plain() -> object:
        try:  # while the page is being replaced there is no document to ask
            return riddle.js(
                'window.loadedBefore !== true && !!document.querySelector(".av-doc") && !window.riddlePage'
                ' && document.querySelector(".av-doc").innerText.includes("Binary search works on any list")'
            )
        except AssertionError:
            return False

    wait_for(plain, "the page to load again plain, with the note's text", seconds=40)
    assert riddle.js('!!document.querySelector("#rd-root")') is False and thrown(riddle) == []



def test_with_no_layout_built_the_note_reads_and_the_page_says_how_to_build_it(riddle, built, tmp_path, monkeypatch):
    riddle.say({"text": "By how much at p99?", "quote": P50})
    # A build that holds the board's entry alone, as one made before there was a layout.
    dist = tmp_path / "dist"
    (dist / ".vite").mkdir(parents=True)
    (dist / ".vite/manifest.json").write_text(json.dumps({"src/main.jsx": {"file": "assets/main-A0w.js", "isEntry": True}}))
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    riddle.server.restart()
    riddle.page("open", api_post("/api/show", path=str(riddle.note))["url"])
    riddle.wait('!!document.querySelector(".av-doc")', "the note's page")

    assert riddle.js('document.querySelector("#rd-margin").innerText') == NOT_BUILT
    assert BINARY in riddle.js('document.querySelector(".av-doc").innerText')
    assert riddle.js('[!!window.riddlePage, !!document.querySelector("#rd-root"), document.documentElement.scrollWidth <= innerWidth]') == [False, False, True]
    assert thrown(riddle) == []

    # Built again, the server is started on it and the page loads itself into the layout, thoughts and all.
    mark_document(riddle)
    monkeypatch.setenv("AV_WEB_DIST", str(built))
    riddle.server.restart()
    reloaded(riddle, "the page to load the layout once it is built")
    riddle.wait(f"{SHOWN} === 1", "the note's thought")
    assert cards(riddle) == [["riddle: By how much at p99?"]]



def test_a_drawing_whose_image_cannot_be_fetched_shows_its_caption_and_the_card_still_works(riddle):
    riddle.say({"text": "Two steps.", "quote": INDEX, "sketch": {"kind": "drawing", "svg": DRAWING}})
    riddle.page("network", "route", "**/drawing/**", "--abort")
    opened(riddle)
    # The drawing is read in the thread pane the cell opens.
    riddle.js('(document.querySelector(".rd-card .rd-cell-open").click(), true)')
    image = 'document.querySelector("#rd-thread-pane img")'
    riddle.wait(f"!!{image} && {image}.complete", "the image's request to fail")
    assert riddle.js(f"{image}.naturalWidth") == 0
    caption = "Each word has a list of notes."
    assert riddle.js(f'[{image}.alt, document.querySelector("#rd-thread-pane figcaption").textContent]') == [caption, caption]
    assert riddle.js("document.documentElement.scrollWidth <= innerWidth") is True and thrown(riddle) == []
    press(riddle, "Next")
    riddle.wait('document.querySelector("#rd-thread-pane figcaption").textContent === "Two lists are crossed for two words."', "the second step's words")
    assert "Step 2 of 2" in riddle.js('document.querySelector("#rd-thread-pane").innerText')

    # The address answers again: a step asked for from here on shows its image.
    riddle.page("network", "unroute")
    press(riddle, "Back")
    riddle.wait(f"{image}.complete && {image}.naturalWidth > 0", "the first step's image")
    press(riddle, "Resolve", within="#rd-thread-pane")
    riddle.wait('document.querySelector("#rd-margin .rd-card .rd-states")?.textContent.includes("Resolved")', "the card to say it is resolved")
    assert riddle.stored()["thoughts"][0]["state"] == "resolved"



def test_a_question_being_typed_on_a_passage_is_still_on_it_after_the_page_loads_again(riddle):
    opened(riddle)
    select(riddle, "p50 latency dropped")
    call(riddle, "Ask")
    riddle.page("type", FIELD, "Half a question")
    riddle.wait(f'{KEPT_TEXT} === "Half a question"', "the typed text to be kept")
    # The caret is put mid-word, so only a kept place brings the field back focused on it.
    riddle.js(f'(() => {{ const field = document.querySelector("{FIELD}"); field.focus(); field.setSelectionRange(4, 4); }})()')
    riddle.js("window.scrollTo(0, 200)")
    scrolled = riddle.js("window.scrollY")
    reload(riddle)
    assert typed(riddle) == "Half a question"
    wait_for(lambda: riddle.js(f'document.activeElement === document.querySelector("{FIELD}")') is True, "the field to hold the focus")
    assert riddle.js(f'document.querySelector("{FIELD}").selectionStart') == 4
    if scrolled:
        wait_for(lambda: riddle.js("window.scrollY") == scrolled, "the scroll to come back")
    assert riddle.js('document.querySelector("#rd-bar-about").textContent') == "On: “p50 latency dropped”"



@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root may read any file")
def test_a_send_on_a_note_the_server_may_not_read_is_refused_in_words(riddle, riddle_home):
    opened(riddle)
    add(riddle, "Is it sorted upstream?")
    log_at = riddle_home.log.stat().st_size
    riddle.note.chmod(0)
    try:
        riddle.page("click", SEND)
        riddle.wait(f'!{STORE}.sending && {STORE}.alert !== ""', "the turn to be answered")
        said = line(riddle, "alert")
    finally:
        riddle.note.chmod(0o644)
    assert listed(riddle) == ["Chat Is it sorted upstream?"] and not riddle.kept.exists()
    # The shared server's log holds every test's output: only what this press added must be traceback-free.
    assert "search.md" in said and "Traceback" not in riddle_home.log.read_bytes()[log_at:].decode(), said



# What the page's storage may hold that no page wrote: a number, a null, a draft with no id, one whole draft,
# a question with no passage, and a text that is no text.
RUBBISH = {"drafts": [7, None, {"call": "chat", "text": "No id"}, {"id": "0123456789abcdef01234567", "call": "chat", "text": "A whole draft"},
                      {"id": "0123456789abcdef01234568", "call": "ask", "text": "No passage"}], "text": 7}


def test_a_storage_that_holds_rubbish_or_refuses_a_write_costs_the_page_no_draft(riddle):
    opened(riddle)
    # Written as the page goes, after the page's own last write.
    riddle.js(f'(addEventListener("pagehide", () => localStorage.setItem(riddlePage["key"], {json.dumps(json.dumps(RUBBISH))})), true)')
    reload(riddle)
    assert listed(riddle) == ["Chat A whole draft"] and typed(riddle) == "" and thrown(riddle) == []

    riddle.js('(Storage.prototype.setItem = () => { throw new DOMException("the storage is full", "QuotaExceededError"); }, true)')
    add(riddle, "Added while the storage refused")
    assert listed(riddle) == ["Chat A whole draft", "Chat Added while the storage refused"]
    riddle.page("click", SEND)
    sent(riddle, 2)
    assert [text for _, text, _, _ in filed(riddle)] == ["A whole draft", "Added while the storage refused"]
    assert listed(riddle) == [] and thrown(riddle) == []

