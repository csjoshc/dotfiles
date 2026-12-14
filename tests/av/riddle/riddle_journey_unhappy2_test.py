"""The riddle page when a turn or a press is refused, each a whole journey in a real Chrome against a real
server: the sentence the owner reads, that the drafts and the files are as they were, that the same act goes
through once what was in its way is gone, and that a press made twice writes once."""


import json

import pytest
from browser_support import wait_for
from journey_support import held as sent_said
from riddle_browser_support import AGENT_BROWSER, NOTE
from unhappy_support import (
    ADD,
    BINARY,
    CARD,
    FIELD,
    FULL,
    HOLD_ANSWER,
    MENU_OPEN,
    QUOTE_OVER,
    SEND,
    SHOWN,
    STORE,
    TARGET_GONE,
    TEXT_OVER,
    WATCH_POSTS,
    add,
    asked,
    call,
    cards,
    each,
    elsewhere,
    filed,
    held,
    labels,
    line,
    listed,
    mark_document,
    opened,
    press,
    put,
    reload,
    select,
    sent,
    thought_shown,
    thrown,
    touched,
    typed,
)

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

SORTED = "riddle: Only on a sorted list."
ABOUT = 'document.querySelector("#rd-bar-about").textContent'
NOT_AVS = "search.md.riddle.json is not a file av wrote ({}): move it aside"
BUTTONS = ["open", "show", "Reply", "Resolve", "Dismiss"]
PLAIN = NOTE.split("---\n", 2)[2]  # the note with no front matter, so with no riddle: key


def test_a_reply_to_a_thought_dismissed_in_another_window_waits_and_goes_once_it_is_back(riddle):
    made = thought_shown(riddle)
    # The bar points at the thought, as pressing Reply on its cell used to make it.
    riddle.js(f'(riddlePage.store.send({{type: "target", target: {{kind: "thought", id: {made}}}}}), true)')
    pointed = f"Reply to thought {made}: “{BINARY}”"
    riddle.wait(f"{ABOUT} === {json.dumps(pointed)}", "the bar to point at the thought")
    assert riddle.js(ABOUT) == pointed
    add(riddle, "It is sorted upstream.")
    riddle.page("fill", FIELD, "And deduplicated.")

    assert elsewhere(riddle, made, "dismiss")["ok"] is True
    riddle.wait(f"{SHOWN} === 0", "the card to go")
    assert line(riddle, "status") == TARGET_GONE and riddle.js(ABOUT) == "On: the whole note"
    assert each(riddle, "#rd-bar li[data-gone] > span", "part.textContent") == ["Reply It is sorted upstream.", "its thought is gone"]
    assert each(riddle, SEND, "part.textContent") == ["Send"] and typed(riddle) == "And deduplicated."
    assert filed(riddle) == [("riddle", "Only on a sorted list.", None, "dismissed")]

    # Restored there, the reply is one that goes again; the owner points the bar back at the thought.
    assert elsewhere(riddle, made, "restore")["ok"] is True
    riddle.wait(f'{SHOWN} === 1 && !document.querySelector("#rd-bar li[data-gone]")', "the card and its reply to be back")
    assert each(riddle, SEND, "part.textContent") == ["Send 1"]
    riddle.js(f'(riddlePage.store.send({{type: "target", target: {{kind: "thought", id: {made}}}}}), true)')
    riddle.page("click", SEND)
    sent(riddle, 2)
    assert cards(riddle) == [["You: And deduplicated."]]
    assert [(by, text, state) for by, text, _, state in filed(riddle)] == [
        ("riddle", "Only on a sorted list.", "open"), ("you", "It is sorted upstream.", "open"), ("you", "And deduplicated.", "open"),
    ]
    assert len(asked(riddle)) == 2 and listed(riddle) == []


def test_a_message_one_character_past_the_cap_is_stopped_by_the_page_and_the_longest_is_filed(riddle):
    opened(riddle)
    riddle.js(WATCH_POSTS)
    # Counted in characters: an emoji is one, though the page holds it as two units.
    longest = "é😀" * 5000
    put(riddle, longest + "!")
    for button in (ADD, SEND):
        riddle.page("click", button)
        assert line(riddle, "status") == TEXT_OVER and line(riddle, "alert") == ""
    assert typed(riddle) == longest + "!" and listed(riddle) == []
    assert riddle.js("window.posts") == [] and not riddle.kept.exists()

    put(riddle, longest)
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert [text for _, text, _, _ in filed(riddle)] == [longest]
    assert riddle.js(f'document.querySelector("{CARD} .rd-line").textContent') == f"You: {longest}"
    assert typed(riddle) == "" and riddle.js("document.documentElement.scrollWidth <= innerWidth") is True



def test_a_passage_at_the_cap_is_called_on_and_one_character_past_it_is_refused_in_words(riddle):
    at_cap = ("word " * 600).strip() + "s"
    riddle.note.write_text(f"{NOTE}\n{at_cap}\n\n{at_cap}s\n")
    opened(riddle)
    add(riddle, "A draft that waits")
    # By the keys. After the click on Add the note's keys are the page's own until Enter starts them:
    # Enter opens the calls of the first block and Esc puts them away. Then End goes to the note's
    # last block, which is one character too long, and Enter calls on it.
    riddle.js('document.querySelector(".av-doc").focus()')
    riddle.page("press", "Enter")
    riddle.wait(MENU_OPEN, "the calls of the first block")
    riddle.page("press", "Escape")
    riddle.wait(f"!({MENU_OPEN})", "the calls put away")
    riddle.page("press", "End")
    riddle.page("press", "Enter")
    riddle.wait(f'{STORE}.status === {json.dumps(QUOTE_OVER)}', "the page to say the passage is too long")
    assert riddle.js(MENU_OPEN) is False and listed(riddle) == ["Chat A draft that waits"]

    riddle.page("press", "ArrowUp")
    riddle.page("press", "Enter")
    call(riddle, "Riddle this")
    assert held(riddle, "status") == "" and len(listed(riddle)) == 2
    riddle.page("click", SEND)
    sent(riddle, 2)
    assert [thought["quote"] for thought in riddle.stored()["thoughts"]] == [None, at_cap]



def test_a_fifty_first_draft_is_refused_in_words_said_to_be_left_out_once_the_fifty_are_sent_and_goes_with_the_next_send(riddle):
    opened(riddle)
    riddle.js(WATCH_POSTS)
    made = riddle.js(f"""(() => {{
      const field = document.querySelector("{FIELD}"), add = document.querySelector("{ADD}");
      for (let number = 1; number <= 50; number += 1) {{
        field.value = `Draft ${{number}}`;
        field.dispatchEvent(new Event("input", {{ bubbles: true }}));
        add.click();
      }}
      return {STORE}.drafts.length;
    }})()""")
    assert made == 50
    add(riddle, "The fifty-first")
    assert line(riddle, "alert") == FULL
    assert typed(riddle) == "The fifty-first" and len(listed(riddle)) == 50
    assert each(riddle, SEND, "part.textContent") == ["Send 50"]

    # Send takes the fifty that fit. The list is then empty, so nothing says the turn is full any more: the
    # status says what was sent and that the text in the field was left out. It goes with the next press.
    left_out = f"{sent_said(50)} The text in the field was left out: add it now."
    riddle.page("click", SEND)
    riddle.wait(f"!{STORE}.sending && {STORE}.status === {json.dumps(left_out)}", "the turn of 50 to be answered")
    assert typed(riddle) == "The fifty-first" and listed(riddle) == []
    assert [line(riddle, "alert"), line(riddle, "status")] == ["", left_out]
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert line(riddle, "alert") == "" and typed(riddle) == ""
    texts = [f"Draft {number}" for number in range(1, 51)] + ["The fifty-first"]
    assert [text for _, text, _, _ in filed(riddle)] == texts
    assert [len(body["calls"]) for _, body in riddle.js("window.posts")] == [50, 1] and len(asked(riddle)) == 51
    assert riddle.js(SHOWN) == 51



def test_a_press_on_a_thoughts_file_av_did_not_write_is_refused_in_the_servers_words(riddle):
    thought_shown(riddle)
    good = riddle.kept.read_bytes()
    riddle.kept.write_text('{"notes": "mine"}')
    press(riddle, "Resolve")
    riddle.wait(f'{STORE}.alert !== ""', "the refusal to be said")
    assert line(riddle, "alert") == NOT_AVS.format("a thoughts file needs version")
    # The card is as it was, the note still reads, and the file is the one that was put there.
    assert cards(riddle) == [[SORTED]] and labels(riddle) == BUTTONS
    assert BINARY in riddle.js('document.querySelector(".av-doc").innerText')
    assert riddle.kept.read_text() == '{"notes": "mine"}' and thrown(riddle) == []

    riddle.kept.write_bytes(good)
    press(riddle, "Resolve")
    riddle.wait(f'document.querySelector("{CARD} .rd-states")?.textContent.includes("Resolved")', "the card to say it is resolved")
    assert riddle.stored()["thoughts"][0]["state"] == "resolved"



def test_the_alert_of_a_refused_press_goes_once_the_same_press_works(riddle):
    thought_shown(riddle)
    good = riddle.kept.read_bytes()
    riddle.kept.write_text('{"notes": "mine"}')
    press(riddle, "Resolve")
    riddle.wait(f'{STORE}.alert !== ""', "the refusal to be said")
    riddle.kept.write_bytes(good)
    press(riddle, "Resolve")
    riddle.wait(f'document.querySelector("{CARD} .rd-states")?.textContent.includes("Resolved")', "the card to say it is resolved")
    assert line(riddle, "alert") == ""



@pytest.mark.parametrize(
    ("broken", "said"),
    [
        ("{}", NOT_AVS.format("a thoughts file needs version")),
        ("thoughts, by hand", NOT_AVS.format("Expecting value: line 1 column 1 (char 0)")),
        ('{"version": 2, "thoughts": []}', "search.md.riddle.json: a thoughts file of version 2 was written by a newer av: update av"),
    ],
    ids=["an empty object", "no JSON", "a newer version"],
)
def test_a_thoughts_file_av_cannot_read_is_said_and_the_page_recovers_once_it_is_restored(riddle, broken, said):
    thought_shown(riddle)
    good = riddle.kept.read_bytes()
    add(riddle, "Is it sorted upstream?")
    riddle.kept.write_text(broken)
    touched(riddle, f'{STORE}.said !== ""', "the page to hear the thoughts cannot be read")
    assert line(riddle, "alert", "#rd-margin") == said
    assert cards(riddle) == [[SORTED]] and labels(riddle) == BUTTONS

    riddle.page("click", SEND)
    riddle.wait(f'{STORE}.alert !== ""', "the turn's refusal to be said")
    assert line(riddle, "alert") == said and held(riddle, "sending") is False
    assert listed(riddle) == ["Chat Is it sorted upstream?"]
    assert riddle.kept.read_text() == broken and asked(riddle) == []

    riddle.kept.write_bytes(good)
    touched(riddle, f'{STORE}.said === ""', "the page to hear the thoughts are read again")
    assert line(riddle, "alert", "#rd-margin") == "" and cards(riddle) == [[SORTED]]
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert line(riddle, "alert") == "" and listed(riddle) == []
    assert [(by, text) for by, text, _, _ in filed(riddle)] == [("riddle", "Only on a sorted list."), ("you", "Is it sorted upstream?")]



def test_a_send_on_a_note_that_lost_its_riddle_key_unheard_is_refused_in_the_servers_words(riddle):
    # The stream is down, so nothing tells the page that the note is a plain doc now.
    riddle.page("network", "route", "**/events", "--abort")
    opened(riddle, hears=False)
    add(riddle, "Is it sorted upstream?")
    riddle.note.write_text(PLAIN)
    riddle.page("click", SEND)
    riddle.wait(f'!{STORE}.sending && {STORE}.alert !== ""', "the refusal to be said")
    assert line(riddle, "alert") == "search.md is not a riddle note: its front matter has no riddle: key"
    assert listed(riddle) == ["Chat Is it sorted upstream?"] and not riddle.kept.exists() and asked(riddle) == []

    riddle.note.write_text(NOTE)
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert [text for _, text, _, _ in filed(riddle)] == ["Is it sorted upstream?"] and listed(riddle) == []



def test_a_draft_on_words_cut_from_the_note_before_send_is_filed_and_its_card_says_they_are_gone(riddle):
    opened(riddle)
    select(riddle, "sorted or not")
    call(riddle, "Riddle this")
    row = ["Riddle this On: “sorted or not”"]
    assert listed(riddle) == row
    riddle.note.write_text(NOTE.replace("any list, sorted or not, so", "any sorted list, so"))
    touched(riddle, '!document.querySelector(".av-doc").innerText.includes("sorted or not")', "the page to show the note without the words")
    assert listed(riddle) == row, "the draft outlives the note's text being drawn again"

    riddle.page("click", SEND)
    sent(riddle, 1)
    assert each(riddle, f"{CARD} :is(.rd-about, .rd-states span, .rd-line)", "part.textContent") == [
        "About “sorted or not”", "Waiting — no agent connected", "These words are no longer in the note", "You: Riddle this",
    ]
    assert labels(riddle) == ["open", "Reply", "Resolve", "Dismiss"] and riddle.js('document.querySelectorAll(".rd-mark").length') == 0
    assert [(one["quote"], one["messages"][0]["call"]) for one in riddle.stored()["thoughts"]] == [("sorted or not", "challenge")]
    assert len(asked(riddle)) == 1



def test_a_note_that_loses_its_riddle_key_loads_as_a_plain_doc_and_comes_back_with_its_thoughts(riddle):
    thought_shown(riddle)
    add(riddle, "A draft that waits")
    stored = riddle.kept.read_bytes()
    mark_document(riddle)
    riddle.note.write_text(PLAIN)
    touched(riddle, 'window.loadedBefore !== true && !!document.querySelector(".av-doc")', "the page to load again as a plain doc")
    drawn = riddle.js('[document.body.classList.contains("av-riddle"), document.querySelectorAll("[id^=rd-]").length, !!window.riddlePage]')
    assert drawn == [False, 0, False]
    assert riddle.js('getComputedStyle(document.querySelector("#av-panel")).display') != "none", "the side panel is back"
    assert BINARY in riddle.js('document.querySelector(".av-doc").innerText')
    assert riddle.kept.read_bytes() == stored

    mark_document(riddle)
    riddle.note.write_text(NOTE)
    touched(riddle, f"window.loadedBefore !== true && !!window.riddlePage && {STORE}.setup !== null", "the page to load the layout again")
    riddle.wait(f"{SHOWN} === 1", "the note's thought")
    assert cards(riddle) == [[SORTED]] and listed(riddle) == ["Chat A draft that waits"]
    assert riddle.kept.read_bytes() == stored



def test_a_press_and_a_send_after_the_note_was_deleted_are_refused_in_words_and_lose_nothing(riddle, riddle_home):
    thought_shown(riddle)
    log_at = riddle_home.log.stat().st_size
    stored = riddle.kept.read_bytes()
    add(riddle, "Is it sorted upstream?")
    riddle.page("fill", FIELD, "And deduplicated?")
    riddle.js(WATCH_POSTS)
    riddle.note.unlink()

    press(riddle, "Resolve")
    riddle.wait(f'{STORE}.alert !== ""', "the press's refusal to be said")
    assert line(riddle, "alert") == "search.md is not there"
    assert cards(riddle) == [[SORTED]] and labels(riddle) == BUTTONS
    # Send takes the alert away, and its own refusal puts the sentence back.
    riddle.page("click", SEND)
    riddle.wait(f'window.posts.length === 2 && !{STORE}.sending && {STORE}.alert !== ""', "the turn's refusal to be said")
    assert line(riddle, "alert") == "search.md is not there"
    assert listed(riddle) == ["Chat Is it sorted upstream?", "Chat And deduplicated?"] and typed(riddle) == ""
    assert thrown(riddle) == [] and riddle.kept.read_bytes() == stored and asked(riddle) == []
    assert "Traceback" not in riddle_home.log.read_bytes()[log_at:].decode(), "the server raised nothing either"

    riddle.note.write_text(NOTE)
    riddle.page("click", SEND)
    sent(riddle, 2)
    assert [text for by, text, _, _ in filed(riddle) if by == "you"] == ["Is it sorted upstream?", "And deduplicated?"]
    assert listed(riddle) == [] and len(asked(riddle)) == 2 and line(riddle, "alert") == ""



# What a double click on each button of the margin posts, and the state it leaves its thought in.
WRITES = {"Resolve": ("resolve", "resolved"), "Dismiss": ("dismiss", "dismissed"), "Undo": ("restore", "open"), "Restore": ("restore", "open")}


@pytest.mark.parametrize("label", WRITES)
def test_a_double_click_on_a_button_that_writes_writes_once(riddle, label):
    # With its stream down the page changes by the answers to its own presses alone, so nothing moves
    # under the pointer between the two clicks.
    riddle.page("network", "route", "**/events", "--abort")
    made = thought_shown(riddle, hears=False)
    if label in ("Undo", "Restore"):
        press(riddle, "Dismiss")
        riddle.wait(f"{STORE}.undo !== null", "the dismiss to be answered")
    if label == "Restore":
        # Loaded again the page offers no Undo: the list of what was dismissed alone, under a card that stays.
        riddle.say({"text": "Which Friday?"})
        reload(riddle)
        riddle.page("click", "#rd-margin details summary")
    act, state = WRITES[label]
    riddle.js(WATCH_POSTS)
    riddle.js(HOLD_ANSWER % '"/thought"')
    # The second click lands while the first press is still out.
    press(riddle, label)
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")
    riddle.wait("window.held > 0", "the press to be posted")
    assert riddle.js("window.posts") == [["thought", {"id": made, "act": act}]]
    riddle.js("(window.release(), true)")
    riddle.wait(f'{STORE}.thoughts[0].state === "{state}"', "the press to be answered")
    assert riddle.js("window.posts.length") == 1 and riddle.stored()["thoughts"][0]["state"] == state
    assert line(riddle, "alert") == ""



def test_a_double_click_on_dismiss_takes_one_card_though_the_next_moves_under_the_pointer(riddle):
    for text in ("Only on a sorted list.", "Sort it first, then."):
        riddle.say({"text": text, "quote": BINARY})
    opened(riddle)
    riddle.wait(f"{SHOWN} === 2", "both cards, one under the other")
    riddle.js(WATCH_POSTS)
    # Each click as the page gets it: how the browser counts it, the button and its card, and where it came.
    riddle.js(
        '(window.clicks = [], document.addEventListener("click", (click) => window.clicks.push('
        '[click.detail, click.target.textContent, click.target.closest("[data-thought]").dataset.thought, click.clientX, click.clientY]), true), true)'
    )
    press(riddle, "Dismiss", f'{CARD}[data-thought="1"]')
    # The answer is in before a hand has clicked twice: the second card stands where the first one did.
    riddle.wait(f"{SHOWN} === 1", "the first card to go")
    # A browser counts the second click of a double click as 2, on whatever stands under the pointer then.
    # The driver's `dblclick` is two real clicks now (each counted afresh on the new element), so the
    # counted-second click is dispatched as the browser counts it, where the first one landed.
    x, y = riddle.js("window.clicks[0].slice(3)")
    riddle.js(
        f'document.querySelector(\'{CARD}[data-thought="2"] button:nth-of-type(4)\')'
        f'.dispatchEvent(new MouseEvent("click", {{detail: 2, clientX: {x}, clientY: {y}, bubbles: true}}))'
    )
    first, second = riddle.js("window.clicks")
    assert (first[:3], second[:3]) == ([1, "Dismiss", "1"], [2, "Dismiss", "2"])
    assert abs(first[3] - second[3]) <= 1 and abs(first[4] - second[4]) <= 1, "the second click came where the first one did"
    states = lambda: [one["state"] for one in riddle.stored()["thoughts"]]
    posted = riddle.js("window.posts.length")
    wait_for(lambda: states().count("dismissed") == posted, "every press that was posted to be written")
    assert states() == ["dismissed", "open"]



def test_a_double_click_on_send_files_the_turn_once(riddle):
    riddle.page("network", "route", "**/events", "--abort")  # as above: nothing moves between the two clicks
    opened(riddle, hears=False)
    add(riddle, "Is it sorted upstream?")
    riddle.js(WATCH_POSTS)
    riddle.js(HOLD_ANSWER % '"/turn"')
    press(riddle, "Send 1", "#rd-bar")
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")
    riddle.wait("window.held > 0", "the turn to be posted")
    riddle.js("(window.release(), true)")
    sent(riddle, 1)
    assert riddle.js("window.posts.length") == 1
    assert [text for _, text, _, _ in filed(riddle)] == ["Is it sorted upstream?"] and len(asked(riddle)) == 1

