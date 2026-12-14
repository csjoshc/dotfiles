"""The riddle page given hostile or odd content, and the owner's own slips, each a whole journey in a real
Chrome against a real server: what riddle or the owner wrote is shown as the characters it is and stored as
it was sent; long, many or non-Latin thoughts leave the page inside its window and answering; and a Send
with nothing to say, a selection outside the note and Esc each do no more than they should."""

import json
import time

import pytest
from riddle_browser_support import AGENT_BROWSER, NOTE
from unhappy_support import (
    ADD,
    BINARY,
    CARD,
    ENDS,
    FIELD,
    INDEX,
    INSIDE,
    MARKED,
    MENU_OPEN,
    OVERLAPS,
    P50,
    SEND,
    SHOWN,
    WATCH_ALERTS,
    WATCH_POSTS,
    WATCH_SELECTION,
    add,
    asked,
    call,
    drag,
    drawing,
    each,
    elsewhere,
    filed,
    held,
    line,
    listed,
    opened,
    press,
    put,
    reload,
    select,
    sent,
    settled,
    stepped,
    thought_shown,
    thrown,
    typed,
)

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# Text that would be markup, a control or a link were it ever read as one, and a line that claims to be the owner's.
SCRIPT, IMAGE, CLOSER, LINK, CLAIM = HOSTILE = [
    "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "</textarea>", "[x](javascript:alert(1))", "You: I agree",
]
# The note shows each of them as text between two words, so a thought can quote the line: a quote is
# stored from its first letter to its last.
QUOTES = [f"see {one} here" for one in HOSTILE]
GOAL = "goal: Decide by Friday whether to ship the new search"
HOSTILE_NOTE = NOTE.replace(GOAL, f"goal: {IMAGE} {SCRIPT}") + "\n```\n" + "\n".join(QUOTES) + "\n```\n"
# What only markup makes: none of it may stand in the margin, where a drawing's own image is the one image.
# The margin's own filter field is riddle's one input there, so it alone is not counted as made.
MADE = '#rd-margin :is(script, textarea, a, iframe, img:not(.rd-drawing), [onerror], [href]), #rd-margin input:not([aria-label="Filter thoughts"])'
# Opening a cell's thread by its thought id, and closing it: the sketches are read in the pane.
OPEN = 'document.querySelector(\'#rd-margin .rd-card[data-thought="{}"] .rd-cell-open\').click()'
CLOSE = 'document.querySelector(\'#rd-thread-pane button[aria-label="Close thread"]\').click()'


def test_markup_in_every_part_of_a_thought_is_shown_as_its_characters_and_makes_nothing(riddle):
    riddle.note.write_text(HOSTILE_NOTE)
    opened(riddle)
    riddle.js(WATCH_ALERTS)
    text = "\n".join(HOSTILE)
    sketches = [
        {"kind": "chart", "type": "bar", "title": SCRIPT, "unit": IMAGE, "points": [{"label": one, "value": 1} for one in HOSTILE]},
        {"kind": "flow", "title": IMAGE, "steps": HOSTILE},
        {"kind": "compare", "title": CLOSER, "columns": [{"label": SCRIPT, "items": HOSTILE}, {"label": LINK, "items": HOSTILE}]},
        {"kind": "stack", "title": LINK, "frames": [{"call": one, "returns": one} for one in HOSTILE]},
        drawing(HOSTILE),
    ]
    for quote, sketch in zip(QUOTES, sketches, strict=True):
        assert riddle.say({"text": text, "quote": quote, "sketch": sketch})["ok"] is True, quote
    riddle.wait(f"{SHOWN} === 5", "the five thoughts to reach the page")
    ids = [one["id"] for one in riddle.stored()["thoughts"]]

    def in_pane(thought, selector, read):
        """What a selector finds in an open thought's pane: the sketches are read there, not in the cell."""
        riddle.js(f"({OPEN.format(thought)}, true)")
        riddle.wait(f'document.querySelector("#rd-thread-pane")?.dataset.thought === "{thought}"', f"the pane of thought {thought}")
        found = each(riddle, f"#rd-thread-pane {selector}", read)
        riddle.js(f"({CLOSE}, true)")
        return found

    def checked():
        assert each(riddle, f"{CARD} .rd-about", "part.textContent") == [f"About “{quote}”" for quote in QUOTES]
        # One line a card, all of it riddle's: the line that starts "You:" is part of riddle's text.
        assert each(riddle, f"{CARD} .rd-line", "part.textContent") == [f"riddle: {text}"] * 5
        assert each(riddle, f"{CARD} .rd-who", "part.textContent") == ["riddle"] * 5
        assert in_pane(ids[0], ".rd-points th", "part.textContent") == HOSTILE
        assert in_pane(ids[1], ".rd-flow li", "part.textContent") == HOSTILE
        assert in_pane(ids[2], ".rd-compare :is(th, td)", "part.textContent") == [SCRIPT, LINK] + [one for one in HOSTILE for _ in range(2)]
        for thought, caption in zip(ids, [SCRIPT, IMAGE, CLOSER, LINK, SCRIPT], strict=True):
            assert in_pane(thought, "figcaption", "part.textContent") == [caption]
        assert in_pane(ids[4], "img", "part.alt") == [SCRIPT]
        # A stack and a drawing show a step at a time: stepped to the last, each call and the last caption.
        riddle.js(f"({OPEN.format(ids[3])}, true)")
        riddle.wait(f'document.querySelector("#rd-thread-pane")?.dataset.thought === "{ids[3]}"', "the stack's pane")
        stepped(riddle, ".rd-stack", 4)
        assert each(riddle, "#rd-thread-pane .rd-stack li", "part.textContent") == HOSTILE[::-1]
        riddle.js(f"({CLOSE}, true)")
        riddle.js(f"({OPEN.format(ids[4])}, true)")
        riddle.wait(f'document.querySelector("#rd-thread-pane")?.dataset.thought === "{ids[4]}"', "the drawing's pane")
        stepped(riddle, ".rd-figure", 4)
        assert each(riddle, "#rd-thread-pane :is(.rd-figure figcaption, img)", "part.alt ?? part.textContent") == [CLAIM, CLAIM]
        riddle.js(f"({CLOSE}, true)")
        assert riddle.js(f"document.querySelectorAll({json.dumps(MADE)}).length") == 0
        assert riddle.js('document.querySelectorAll(".rd-mark").length') >= 5 and thrown(riddle) == []

    checked()
    assert riddle.js("window.alerts") == []
    assert riddle.js('document.querySelector("#rd-margin [aria-live=polite]").textContent') == f"riddle answered: About “{QUOTES[-1]}”"
    assert [(by, said) for by, said, _, _ in filed(riddle)] == [("riddle", text)] * 5
    assert [one["quote"] for one in riddle.stored()["thoughts"]] == QUOTES
    # Loaded with the page, they are the same characters and still make nothing.
    reload(riddle)
    riddle.wait(f"{SHOWN} === 5", "the five cards to be drawn again")
    checked()
    press(riddle, "Reply", f'{CARD}[data-thought="{ids[0]}"]')
    assert riddle.js('document.querySelector("#rd-thread-pane").dataset.thought') == str(ids[0])
    assert riddle.js('document.activeElement.id') == "rd-pane-field"
    assert riddle.js('document.querySelectorAll("#rd-bar :is(script, a, img)").length') == 0


def test_markup_the_owner_selects_and_types_is_kept_sent_and_shown_as_its_characters(riddle):
    riddle.note.write_text(HOSTILE_NOTE)
    opened(riddle)
    typed_in = f"{CLOSER}{SCRIPT} [x](javascript:x)"
    put(riddle, typed_in)
    riddle.wait(f'JSON.parse(localStorage.getItem(riddlePage["key"]) ?? "{{}}").text === {json.dumps(typed_in)}', "the typed text to be kept")
    reload(riddle)
    riddle.js(WATCH_ALERTS)
    # The note's own setup, shown as the text the owner wrote in its front matter.
    assert each(riddle, "#rd-setup dd", "part.textContent")[0] == f"{IMAGE} {SCRIPT}"
    assert riddle.js('document.querySelectorAll("#rd-setup :is(script, img)").length') == 0
    assert typed(riddle) == typed_in
    assert riddle.js('document.querySelectorAll("#rd-bar :is(script, a, img), #rd-bar textarea").length') == 1, "the field alone"

    select(riddle, QUOTES[1])
    riddle.wait(MENU_OPEN, "the menu to open")
    assert riddle.js('document.querySelector("#rd-menu [role=toolbar]").getAttribute("aria-label")') == f"On: “{QUOTES[1]}”"
    call(riddle, "Draw")
    assert each(riddle, "#rd-bar li .rd-bar-said", "part.textContent") == [f"Draw {typed_in}"]
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert each(riddle, f"{CARD} :is(.rd-about, .rd-line)", "part.textContent") == [f"About “{QUOTES[1]}”", f"You: {typed_in}"]
    assert riddle.js(f'document.querySelectorAll({json.dumps(MADE)}).length + document.querySelectorAll("#rd-bar :is(script, a, img)").length') == 0
    assert riddle.js("window.alerts") == [] and thrown(riddle) == []
    stored = riddle.stored()["thoughts"][0]
    assert (stored["quote"], stored["messages"][0]["text"]) == (QUOTES[1], typed_in)



@pytest.mark.parametrize("width", [1280, 375])
def test_the_longest_content_av_takes_stays_inside_the_window_and_the_page_still_answers(riddle, width):
    label = "L" * 200
    spaced = ("label " * 34)[:200].strip()
    answers = [
        {"text": "W" * 10_000, "quote": P50},
        {"text": "x", "quote": BINARY, "sketch": {
            "kind": "chart", "type": "bar", "title": label, "unit": label,
            "points": [{"label": label if at % 2 else spaced, "value": 10 ** at} for at in range(12)],
        }},
        {"text": "x", "quote": INDEX, "sketch": drawing([f"{step} {label}" for step in range(1, 13)])},
        {"text": "x", "sketch": {"kind": "compare", "title": label, "columns": [{"label": label, "items": [label] * 6}] * 3}},
        {"text": "x", "sketch": {"kind": "flow", "title": label, "steps": [label] * 7}},
        {"text": "x", "sketch": {"kind": "stack", "title": label, "frames": [{"call": label, "returns": label}] * 7}},
    ]
    for answer in answers:
        said = riddle.say(answer)
        assert said["ok"] is True, said
    opened(riddle, width, 900)
    riddle.wait(f"{SHOWN} === 6", "the six cards")
    assert riddle.js(INSIDE) == {"page": True, "out": []}
    # The long message wraps inside the pane: every character of it is there, and none is cut off.
    riddle.js(f"({OPEN.format(1)}, true)")
    riddle.wait('document.querySelector("#rd-thread-pane")?.dataset.thought === "1"', "the pane of the long message")
    wrapped = riddle.js('((said) => [said.textContent.length, said.scrollWidth <= said.clientWidth + 1, said.getBoundingClientRect().height > 200])(document.querySelector("#rd-thread-pane .rd-line"))')
    assert wrapped == [len("riddle: ") + 10_000, True, True]
    riddle.js(f"({CLOSE}, true)")
    riddle.js(f"({OPEN.format(3)}, true)")
    riddle.wait('document.querySelector("#rd-thread-pane")?.dataset.thought === "3"', "the drawing's pane")
    assert "Step 1 of 12" in riddle.js('document.querySelector("#rd-thread-pane .rd-steps").innerText')
    riddle.js(f"({CLOSE}, true)")

    began = time.monotonic()
    press(riddle, "Dismiss", f'{CARD}[data-thought="1"]')
    riddle.wait(f"{SHOWN} === 5", "the first card to go")
    assert time.monotonic() - began < 5 and riddle.stored()["thoughts"][0]["state"] == "dismissed"
    assert riddle.js(INSIDE) == {"page": True, "out": []}



# A line of Arabic and Hebrew, emoji with a skin tone and joined ones, letters with combining accents, and Japanese.
UNICODE_LINE = "مرحبا بالعالم, שלום עולם: 👩🏽‍💻 and 👍🏿 over cafe\u0301 man\u0303ana, then 検索は速い。"
QUOTED = "שלום עולם: 👩🏽‍💻 and 👍🏿 over cafe\u0301 man\u0303ana"
ANSWER = "نعم 👨‍👩‍👧‍👦 e\u0301 検索 ✓"


def test_a_quote_and_a_message_in_other_scripts_are_marked_and_stored_as_they_were_sent(riddle):
    riddle.note.write_text(f"{NOTE}\n{UNICODE_LINE}\n")
    opened(riddle)
    made = riddle.say({"text": ANSWER, "quote": QUOTED})["thought"]
    riddle.wait(f'document.querySelectorAll(\'.rd-mark[data-thought="{made}"]\').length > 0', "the quote's marks")
    assert riddle.js(MARKED % (json.dumps(QUOTED), made)) <= 2
    assert each(riddle, f"{CARD} :is(.rd-about, .rd-line)", "part.textContent") == [f"About “{QUOTED}”", f"riddle: {ANSWER}"]

    # The owner's own: a passage of Japanese selected on the page, and a question typed in three scripts.
    question = "なぜ速い? 🤷🏻‍♀️ pourquoi\u0301 لماذا"
    put(riddle, question)
    select(riddle, "検索は速い")
    call(riddle, "Riddle this")
    riddle.page("click", SEND)
    sent(riddle, 1)
    riddle.wait('document.querySelectorAll(\'.rd-mark[data-thought="2"]\').length > 0', "the owner's passage to be marked")
    assert riddle.js(MARKED % (json.dumps("検索は速い"), 2)) <= 2

    stored = riddle.stored()["thoughts"]
    assert [(one["quote"], one["messages"][0]["text"]) for one in stored] == [(QUOTED, ANSWER), ("検索は速い", question)]
    raw = riddle.kept.read_bytes()
    assert all(said.encode() in raw for said in (QUOTED, ANSWER, question)), "written as the characters, not as escapes"



def test_a_quote_that_ends_in_a_letter_with_a_combining_mark_keeps_the_mark(riddle):
    riddle.note.write_text(f"{NOTE}\n{UNICODE_LINE}\n\nसब को नमस्ते कहा।\n")
    opened(riddle)
    quotes = ["and 👍🏿 over cafe\u0301", "को नमस्ते"]
    for quote in quotes:
        assert riddle.say({"text": "Noted.", "quote": quote})["ok"] is True
    riddle.wait(f"{SHOWN} === 2", "both thoughts")
    assert [one["quote"] for one in riddle.stored()["thoughts"]] == quotes
    assert each(riddle, f"{CARD} .rd-about", "part.textContent") == [f"About “{quote}”" for quote in quotes]



def test_a_passage_of_emoji_alone_is_marked_and_its_card_does_not_say_the_words_are_gone(riddle):
    riddle.note.write_text(f"{NOTE}\n{UNICODE_LINE}\n")
    opened(riddle)
    select(riddle, "👍🏿")
    call(riddle, "Riddle this")
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert riddle.stored()["thoughts"][0]["quote"] == "👍🏿"
    assert each(riddle, f"{CARD} .rd-states span", "part.textContent") == ["Waiting — no agent connected"]
    assert riddle.js(MARKED % (json.dumps("👍🏿"), 1)) is not None



def test_words_that_stand_twice_in_a_paragraph_are_marked_where_the_owner_selected_them(riddle):
    opened(riddle)
    select(riddle, "per", after="per query or ")
    selected = riddle.js("getSelection().getRangeAt(0).getBoundingClientRect().left")
    call(riddle, "Riddle this")
    riddle.page("click", SEND)
    sent(riddle, 1)
    riddle.wait('document.querySelectorAll(".rd-mark").length > 0', "the passage's mark")
    assert abs(riddle.js('document.querySelector(".rd-mark").getBoundingClientRect().left') - selected) <= 2



def test_sixty_thoughts_load_stand_clear_of_each_other_and_a_press_still_answers(riddle):
    quotes = [P50, BINARY, INDEX, "cache results per query or per user"]
    for number in range(1, 61):
        answer = {"text": f"Thought {number}"} | ({"quote": quotes[number % 4]} if number % 3 else {})
        assert riddle.say(answer)["ok"] is True
    opened(riddle)
    riddle.wait(f"{SHOWN} === 60", "sixty cards")
    assert riddle.js(OVERLAPS) == []
    assert sorted(int(one) for one in each(riddle, CARD, "part.dataset.thought")) == list(range(1, 61))
    # The last card can be scrolled to, and stands clear of the bar when it is.
    riddle.js("scrollTo(0, document.documentElement.scrollHeight)")
    riddle.wait("scrollY > innerHeight", "the page to scroll")
    last = f'[...document.querySelectorAll("{CARD}")].at(-1).getBoundingClientRect()'
    assert riddle.js(f'{last}.bottom <= document.querySelector("#rd-bar").getBoundingClientRect().top + 1') is True

    began = time.monotonic()
    press(riddle, "Dismiss", f'{CARD}[data-thought="60"]')
    riddle.wait(f"{SHOWN} === 59", "the dismissed card to go")
    assert time.monotonic() - began < 5
    assert [one["state"] for one in riddle.stored()["thoughts"]].count("dismissed") == 1
    assert riddle.js(OVERLAPS) == [] and riddle.js("document.documentElement.scrollWidth <= innerWidth") is True



def test_the_list_of_the_dismissed_stands_clear_of_the_setup_bar_when_no_card_is_left(riddle):
    made = thought_shown(riddle)
    assert elsewhere(riddle, made, "dismiss")["ok"] is True
    riddle.wait('!!document.querySelector("#rd-margin details")', "the list of the dismissed")
    reached = riddle.js("""(() => {
      const list = document.querySelector("#rd-margin details summary");
      const box = list.getBoundingClientRect();
      const bar = document.querySelector("#rd-setup").getBoundingClientRect();
      return [box.top >= bar.bottom, document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2) === list];
    })()""")
    assert reached == [True, True], "under the setup bar, where a click lands on the bar"



def test_a_selection_inside_a_card_or_the_bar_opens_no_menu(riddle):
    thought_shown(riddle)
    add(riddle, "A draft that waits")
    riddle.js(WATCH_SELECTION)
    chosen = "getSelection().toString()"
    for part in (f"{CARD} .rd-line", "#rd-bar li .rd-bar-text"):
        drag(riddle, *riddle.js(ENDS % json.dumps(part)))
        assert riddle.js(chosen) != "", f"nothing of {part} was selected"
        settled(riddle)
        assert riddle.js(MENU_OPEN) is False, part
    # From a card back into the note: the selection began outside the note, and is no passage of it.
    start, _ = riddle.js(ENDS % json.dumps(f"{CARD} .rd-line"))
    _, end = riddle.js(ENDS % json.dumps(".av-doc p:last-of-type"))
    drag(riddle, start, (end[0] - 200, end[1]))
    assert "decided" in riddle.js(chosen) or "cache" in riddle.js(chosen), "the drag reached the note"
    settled(riddle)
    assert riddle.js(MENU_OPEN) is False
    # In the field, where selecting is editing.
    riddle.page("fill", FIELD, "Typed and then selected")
    riddle.js(f'document.querySelector("{FIELD}").select()')
    settled(riddle)
    assert riddle.js(MENU_OPEN) is False and held(riddle, "target") == {"kind": "note"}
    assert listed(riddle) == ["Chat A draft that waits"] and typed(riddle) == "Typed and then selected"



def test_a_selection_dragged_from_the_note_into_a_card_calls_on_the_notes_part_alone(riddle):
    riddle.say({"text": "Per query is smaller.", "quote": "cache results per query or per user"})
    opened(riddle)
    riddle.wait(f"{SHOWN} === 1", "the thought's card")
    riddle.js(WATCH_SELECTION)
    _, in_note = riddle.js(ENDS % json.dumps(".av-doc p:last-of-type"))
    _, in_card = riddle.js(ENDS % json.dumps(f"{CARD} .rd-line"))
    drag(riddle, (in_note[0] - 120, in_note[1]), in_card)
    assert "Per query is smaller" in riddle.js("getSelection().toString()"), "the drag reached the card"
    riddle.wait(MENU_OPEN, "the menu for the note's part")
    call(riddle, "Riddle this")
    # From where the drag began to the note's last word: nothing of the card, whose words the selection held too.
    quote = held(riddle, "drafts[0].quote").strip()
    assert quote in NOTE and quote.endswith("decided.")
    riddle.page("click", SEND)
    sent(riddle, 1)
    stored = riddle.stored()["thoughts"][1]["quote"]
    assert stored in quote and stored.endswith("decided")



def test_esc_closes_the_help_then_the_menu_and_never_what_was_typed_or_drafted(riddle):
    opened(riddle)
    add(riddle, "A draft that waits")
    select(riddle, "p50 latency dropped")
    call(riddle, "Ask")
    riddle.page("type", FIELD, "Half a question")

    def intact():
        assert typed(riddle) == "Half a question" and listed(riddle) == ["Chat A draft that waits"]
        assert held(riddle, "target.quote") == "p50 latency dropped" and line(riddle, "alert") == ""

    # Esc in the field, with nothing open: it is the field's still, and holds what it held.
    riddle.page("press", "Escape")
    intact()
    assert riddle.js("document.activeElement.id") == "rd-field"
    # A menu by a second passage, then the help over it, opened by the keys so the menu is not pressed away.
    select(riddle, BINARY)
    riddle.wait(MENU_OPEN, "the menu to open")
    riddle.js('document.querySelector("#av-help").focus()')
    riddle.page("press", "Enter")
    riddle.wait('!!document.querySelector("dialog[open]")', "the help to open")
    assert riddle.js(MENU_OPEN) is True
    riddle.page("press", "Escape")
    riddle.wait('!document.querySelector("dialog[open]")', "the help to close")
    assert riddle.js(MENU_OPEN) is True, "the first Esc closed the help alone"
    intact()
    riddle.page("press", "Escape")
    riddle.wait(f"!({MENU_OPEN})", "the menu to close")
    intact()
    riddle.page("press", "Escape")
    intact()
    assert not riddle.kept.exists() and thrown(riddle) == []



def test_send_and_add_with_nothing_to_say_do_nothing_and_say_nothing(riddle):
    opened(riddle)
    riddle.js(WATCH_POSTS)
    riddle.page("click", SEND)
    put(riddle, "  \n\t ")
    riddle.page("click", ADD)
    riddle.page("click", SEND)
    riddle.page("press", "Control+Enter")
    assert riddle.js("document.activeElement.id") == "rd-field" and riddle.js("window.posts") == []
    assert [line(riddle, "alert"), line(riddle, "status"), listed(riddle), held(riddle, "sending")] == ["", "", [], False]
    assert each(riddle, SEND, "[part.textContent, part.disabled]") == [["Send", False]]
    assert "No thoughts yet." in riddle.js('document.querySelector("#rd-margin").innerText')
    assert not riddle.kept.exists() and asked(riddle) == [] and thrown(riddle) == []

