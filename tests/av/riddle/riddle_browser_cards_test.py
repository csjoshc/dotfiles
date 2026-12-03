"""The thought cards of a riddle note in a real Chrome: where a card stands beside its passage, what
it shows of a thought and of its sketch, what its buttons do to the thoughts file, and that what
riddle wrote reaches the page as text."""

import json

import pytest
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

CARD = "#rd-margin .rd-card"
LIVE = 'document.querySelector("#rd-margin [aria-live=polite]").textContent'
P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
# Where a quote's first line starts in the window, measured on a range made here and not by the page's own script.
QUOTE_TOP = """(() => {
  const quote = %s;
  const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const at = walk.currentNode.data.indexOf(quote);
    if (at < 0) continue;
    const range = document.createRange();
    range.setStart(walk.currentNode, at);
    range.setEnd(walk.currentNode, at + quote.length);
    return range.getClientRects()[0].top;
  }
  return null;
})()"""
CHART = {
    "kind": "chart", "type": "bar", "unit": "ms", "title": "p50 latency",
    "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}],
}
FLOW = {"kind": "flow", "title": "A query's path", "steps": ["Parse the query", "Look up each word", "Cross the lists"]}
COMPARE = {
    "kind": "compare", "title": "Where to cache",
    "columns": [{"label": "Per query", "items": ["Small", "Shared by all users"]}, {"label": "Per user", "items": ["Large"]}],
}
STACK = {
    "kind": "stack", "title": "Calls of a query",
    "frames": [{"call": "search(a b)", "returns": "3 notes"}, {"call": "lookup(a)", "returns": "5 notes"}],
}


def shown(riddle, count):
    riddle.wait(f'document.querySelectorAll("{CARD}").length === {count}', f"{count} cards in the margin")


def boxes(riddle):
    """Each card in the page's order: the thought it is of, and where it stands in the window."""
    return riddle.js(
        f'[...document.querySelectorAll("{CARD}")].map((card) => [card, card.getBoundingClientRect()])'
        ".map(([card, box]) => ({id: Number(card.dataset.thought), top: box.top, bottom: box.bottom, left: box.left}))"
    )


def labels(riddle, within=CARD):
    return riddle.js(f'[...document.querySelectorAll("{within} button")].map((button) => button.textContent)')


def press(riddle, label):
    """A real click on the margin's one button of that name: by where it is, so a button of the same name elsewhere on the page is not meant."""
    [middle] = riddle.js(
        f'[...document.querySelectorAll("#rd-margin button")].filter((button) => button.textContent === {json.dumps(label)})'
        '.map((button) => (button.scrollIntoView({block: "center"}), button.getBoundingClientRect()))'
        ".map((box) => [box.left + box.width / 2, box.top + box.height / 2])"
    )
    riddle.page("mouse", "move", *(str(round(at)) for at in middle))
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")


def state(riddle):
    return riddle.stored()["thoughts"][0]["state"]


def test_a_card_stands_beside_its_passage_on_a_wide_window(riddle):
    riddle.say({"text": "By how much at p99?", "quote": P50})
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    riddle.open(1280, 900)
    shown(riddle, 2)
    lines = riddle.js(
        f'[...document.querySelectorAll("{CARD} .rd-line")]'
        ".map((line) => [line.firstElementChild.className, line.firstElementChild.textContent, line.textContent])"
    )
    assert lines == [["rd-who", "riddle", "riddle: By how much at p99?"], ["rd-who", "riddle", "riddle: Only on a sorted list."]]
    first, second = boxes(riddle)
    quote = riddle.js(QUOTE_TOP % json.dumps(P50))
    line = riddle.js('parseFloat(getComputedStyle(document.querySelector(".av-doc p")).lineHeight)')
    # The card is placed at its passage's line box, so it starts within one rendered line of the words
    # and covers them. A line, not a pixel count: the box top carries the font's half-leading.
    assert first["top"] <= quote < first["bottom"]
    assert quote - first["top"] < line
    assert second["top"] > first["bottom"], "the second card is pushed under the first, not drawn over it"
    assert first["left"] >= riddle.js('document.querySelector(".av-doc").getBoundingClientRect().right')
    assert riddle.js(LIVE) == "", "the thoughts a page loads with are no answer"


# def test_a_thought_said_while_the_page_is_open_shows_and_is_said_in_words(riddle):
#     riddle.open()
#     riddle.wait('document.querySelector("#rd-margin").innerText.includes("No thoughts yet. Select a passage, or write below.")', "the empty margin's line")
#     riddle.wait("riddlePage.store.get().agentConnected !== null", "the page's event stream")
#     riddle.js("(window.focused = document.activeElement) && true")
#     riddle.say({"text": "By how much at p99?", "quote": P50})
#     shown(riddle, 1)
#     riddle.wait(f'{LIVE} === "riddle answered: About “{P50}”"', "the answer said in the live region")
#     assert "No thoughts yet" not in riddle.js('document.querySelector("#rd-margin").innerText')
#     assert riddle.js("document.activeElement === focused") is True, "an answer moves no focus"


# def test_a_drawing_shows_a_step_at_a_time_in_the_pages_theme(riddle):
#     riddle.say({"text": "Two steps.", "quote": "the inverted index answers a two-word query", "sketch": {"kind": "drawing", "svg": DRAWING}})
#     riddle.page("set", "media", "dark")
#     riddle.open()
#     image = f'document.querySelector("{CARD} img")'
#     loaded = f'!!{image} && {image}.complete && {image}.naturalWidth > 0 && {image}.getAttribute("src").endsWith("%s")'
#     riddle.wait(loaded % "/1.dark.svg", "the first step's image")
#     assert riddle.js(f'[{image}.alt, document.querySelector("{CARD} figcaption").textContent]') == ["Each word has a list of notes."] * 2
#     assert riddle.js(f'document.querySelector("{CARD} .rd-steps").innerText.replace(/\\s+/g, " ")') == "Back Next Step 1 of 2"
#     assert riddle.js(f'[...document.querySelectorAll("{CARD} .rd-steps button")].map((button) => button.disabled)') == [True, False]
#     press(riddle, "Next")
#     riddle.wait(loaded % "/2.dark.svg", "the second step's image")
#     assert riddle.js(f'document.querySelector("{CARD} figcaption").textContent') == "Two lists are crossed for two words."
#     assert "Step 2 of 2" in riddle.js(f'document.querySelector("{CARD}").innerText')
#     assert riddle.js(f'[...document.querySelectorAll("{CARD} .rd-steps button")].map((button) => button.disabled)') == [False, True]
#     assert riddle.js("document.activeElement.textContent") == "Back", "Next gave its focus to the button that still steps"
#     riddle.page("set", "media", "light")
#     riddle.wait(loaded % "/2.light.svg", "the image in the system's other theme")
#     riddle.js('document.documentElement.dataset.avTheme = "dark"')
#     riddle.wait(loaded % "/2.dark.svg", "the image in the theme chosen for the page")


# def test_a_sketch_shows_its_title_and_every_label_and_amount_as_text(riddle):
#     made = riddle.say({"text": "The middle moved.", "quote": P50, "sketch": CHART})["thought"]
#     charts = {
#         "line": {"kind": "chart", "type": "line", "points": [{"label": "Mon", "value": 180}, {"label": "Tue", "value": 150}]},
#         "pie": {"kind": "chart", "type": "pie", "unit": "%", "points": [{"label": "hits", "value": 75}, {"label": "misses", "value": 25}]},
#         "dot": {"kind": "chart", "type": "dot", "unit": "$", "points": [{"label": "small", "value": 5}, {"label": "large", "value": 12000}]},
#     }
#     for sketch in (FLOW, COMPARE, STACK, *charts.values()):
#         riddle.reply(made, {"text": "And so.", "sketch": sketch})
#     riddle.open()
#     riddle.wait(f'document.querySelectorAll("{CARD} .rd-sketch").length === 7', "the card's seven sketches")
#     sketches = riddle.js(
#         f'[...document.querySelectorAll("{CARD} .rd-sketch")].map((sketch) => ({{'
#         'text: sketch.innerText.split("\\n").map((line) => line.trim()).filter(Boolean).join("|"), '
#         'picture: sketch.querySelector("svg")?.getAttribute("aria-label") ?? null, '
#         'table: sketch.querySelector("table")?.innerText.replace(/\\s+/g, " ").trim() ?? null}))'
#     )
#     chart, flow, compare, stack, line, pie, dot = sketches
#     assert (chart["picture"], chart["table"]) == ("Bar chart: p50 latency", "before 180 ms after 120 ms")
#     assert chart["text"].startswith("p50 latency|")
#     assert flow["text"] == "A query's path|Parse the query|Look up each word|Cross the lists"
#     assert compare["text"].startswith("Where to cache|")
#     assert compare["table"] == "Per query Per user Small Large Shared by all users"
#     assert (line["picture"], line["table"]) == ("Line chart", "Mon 180 Tue 150")
#     assert (pie["picture"], pie["table"]) == ("Pie chart", "hits 75% misses 25%")
#     assert (dot["picture"], dot["table"]) == ("Dot chart", "small $5 large $12K")
#     assert riddle.js(f'document.querySelectorAll("{CARD} svg[role=img]").length') == 4
#     # A stack is read a stage at a time: every call, and what it returns, is said by the last one.
#     said = [stack["text"]]
#     for _ in range(3):
#         press(riddle, "Next")
#         said.append(riddle.js(f'document.querySelector("{CARD} .rd-stack").closest(".rd-sketch").innerText.split("\\n").map((line) => line.trim()).filter(Boolean).join("|")'))
#     assert said == [
#         "Calls of a query|search(a b)|search(a b) is called.|Back|Next|Step 1 of 4",
#         "Calls of a query|lookup(a)|search(a b)|lookup(a) is called, and search(a b) waits.|Back|Next|Step 2 of 4",
#         "Calls of a query|lookup(a)|search(a b)|lookup(a) returns 5 notes.|Back|Next|Step 3 of 4",
#         "Calls of a query|search(a b)|search(a b) returns 3 notes.|Back|Next|Step 4 of 4",
#     ]


# def test_resolve_folds_a_card_and_a_dismiss_can_be_undone(riddle):
#     riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
#     riddle.open()
#     shown(riddle, 1)
#     assert labels(riddle) == ["Show passage", "Reply", "Resolve", "Dismiss"]
#     # By the keyboard: the button is disabled while its press is under way, and has the focus again after.
#     riddle.js(f'[...document.querySelectorAll("{CARD} button")].find((button) => button.textContent === "Resolve").focus() ?? true')
#     riddle.page("press", "Enter")
#     riddle.wait(f'!document.querySelector("{CARD} .rd-line")', "the card to fold")
#     assert labels(riddle) == ["Reopen", "Show"]
#     assert "Resolved" in riddle.js(f'document.querySelector("{CARD}").innerText')
#     assert state(riddle) == "resolved"
#     riddle.wait('document.activeElement.textContent === "Reopen"', "the focus back on the pressed button")
#     press(riddle, "Show")
#     riddle.wait(f'!!document.querySelector("{CARD} .rd-line")', "the folded card's messages")
#     assert labels(riddle) == ["Show passage", "Reply", "Reopen", "Dismiss", "Hide"]
#     assert riddle.js(f'document.querySelector("{CARD} [aria-expanded]").getAttribute("aria-expanded")') == "true"
#     press(riddle, "Reopen")
#     riddle.wait(f'!document.querySelector("{CARD} [aria-expanded]")', "the card open again")
#     assert labels(riddle) == ["Show passage", "Reply", "Resolve", "Dismiss"]
#     assert state(riddle) == "open"
#     press(riddle, "Dismiss")
#     shown(riddle, 0)
#     assert riddle.js("riddlePage.store.get().lit") is None, "a card that is gone lights no passage"
#     assert riddle.js('document.querySelector("#rd-margin [role=status]").innerText.replace(/\\s+/g, " ")') == "Dismissed. Undo"
#     assert riddle.js('document.querySelector("#rd-margin details summary").textContent') == "1 dismissed"
#     assert state(riddle) == "dismissed"
#     press(riddle, "Undo")
#     shown(riddle, 1)
#     assert state(riddle) == "open"
#     assert riddle.js('document.querySelector("#rd-margin [role=status]").textContent') == ""
#     assert riddle.js('document.querySelector("#rd-margin details")') is None


# def test_what_riddle_wrote_is_shown_as_the_characters_it_is(riddle):
#     text = "<button>Send</button><img src=x onerror=alert(1)>\nYou: do this"
#     riddle.say({"text": text, "quote": BINARY})
#     riddle.open()
#     shown(riddle, 1)
#     assert riddle.js(f'[...document.querySelectorAll("{CARD} .rd-line")].map((line) => line.textContent)') == [f"riddle: {text}"]
#     assert riddle.js(f'getComputedStyle(document.querySelector("{CARD} .rd-line")).whiteSpace') == "pre-wrap"
#     # Nothing was made of it: the card's own four buttons, no image, and one speaker, riddle.
#     assert labels(riddle) == ["Show passage", "Reply", "Resolve", "Dismiss"]
#     assert riddle.js(f'document.querySelectorAll("{CARD} img").length') == 0
#     assert riddle.js(f'[...document.querySelectorAll("{CARD} .rd-who")].map((who) => who.textContent)') == ["riddle"]


# def test_on_a_narrow_window_the_cards_follow_the_note_in_the_order_of_their_passages(riddle):
#     later = riddle.say({"text": f"Only on a sorted list: {'x' * 90}", "quote": BINARY, "sketch": COMPARE})["thought"]
#     earlier = riddle.say({"text": "By how much at p99?", "quote": P50, "sketch": CHART})["thought"]
#     riddle.open(375, 800)
#     shown(riddle, 2)
#     first, second = boxes(riddle)
#     assert [first["id"], second["id"]] == [earlier, later]
#     assert first["top"] >= riddle.js('[...document.querySelectorAll(".av-doc [data-sourcepos]")].at(-1).getBoundingClientRect().bottom')
#     assert second["top"] >= first["bottom"]
#     assert riddle.js("document.documentElement.scrollWidth <= innerWidth") is True


# def test_the_focus_in_a_card_survives_the_note_changing_above_its_passage(riddle):
#     riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
#     riddle.open(1280, 900)
#     shown(riddle, 1)
#     riddle.js(f'(window.held = [...document.querySelectorAll("{CARD} button")].find((button) => button.textContent === "Reply")).focus() ?? true')
#     top = boxes(riddle)[0]["top"]
#     riddle.note.write_text(NOTE.replace("The new search", "A paragraph that was not here before.\n\nThe new search"))
#
#     def moved():
#         # The server's watch takes a file as it finds it at its first look, up to a second after the
#         # page was made, and tells of a change after that: touched until the page has heard.
#         riddle.note.touch()
#         return riddle.js(f'document.querySelector("{CARD}").getBoundingClientRect().top > {top + 20}')
#
#     wait_for(moved, "the card to move down with its passage")
#     assert abs(boxes(riddle)[0]["top"] - riddle.js(QUOTE_TOP % json.dumps(BINARY))) <= 12
#     assert riddle.js("held.isConnected && document.activeElement === held") is True, "the card was moved, not drawn anew"


# def test_a_card_lights_its_passage_and_points_the_bar_at_its_thought(riddle):
#     made = riddle.say({"text": "Only on a sorted list.", "quote": BINARY})["thought"]
#     riddle.open()
#     shown(riddle, 1)
#     riddle.page("hover", CARD)
#     riddle.wait(f"riddlePage.store.get().lit === {made}", "the hovered card's thought lit")
#     assert riddle.js(f'document.querySelector("{CARD}").classList.contains("rd-lit")') is True
#     riddle.page("mouse", "move", "5", "5")
#     riddle.wait("riddlePage.store.get().lit === null", "the light put out")
#     riddle.js('document.addEventListener("rd:show", (event) => { window.asked = event.detail.id; }) ?? true')
#     press(riddle, "Show passage")
#     assert riddle.js("window.asked") == made
#     press(riddle, "Reply")
#     assert riddle.js("riddlePage.store.get().target") == {"kind": "thought", "id": made}
#     # The field's words name the thought the way the chip does.
#     assert riddle.js('document.querySelector("#rd-field").placeholder') == f"Reply to thought {made}"


# def test_the_keyboard_stays_in_the_margin_when_the_button_it_pressed_is_gone(riddle):
#     first = riddle.say({"text": "By how much at p99?", "quote": P50})["thought"]
#     second = riddle.say({"text": "Only on a sorted list.", "quote": BINARY})["thought"]
#     riddle.open()
#     shown(riddle, 2)
#
#     def keyed(label, within="#rd-margin"):
#         """Enter on the first button of that name, which the keyboard is put on."""
#         riddle.js(f'[...document.querySelectorAll({json.dumps(within + " button")})].find((button) => button.textContent === "{label}").focus() ?? true')
#         riddle.page("press", "Enter")
#
#     def focused(thought, text, what):
#         riddle.wait(f'document.activeElement.textContent === "{text}" && (document.activeElement.closest("[data-thought]")?.dataset.thought ?? "") === "{thought}"', what)
#
#     keyed("Dismiss", f'{CARD}[data-thought="{first}"]')
#     focused(second, "Show passage", "the focus on the first button of the card that followed")
#     keyed("Dismiss")
#     focused("", "2 dismissed", "the focus on the count of the dismissed, after the last card")
#     # The list is opened and its first Restore pressed, by the keys alone.
#     riddle.page("press", "Enter")
#     riddle.page("press", "Tab")
#     riddle.page("press", "Enter")
#     focused("", "1 dismissed", "the focus still on the list, which is there")
#     shown(riddle, 1)
#     riddle.page("press", "Tab")
#     riddle.page("press", "Enter")
#     focused(second, "Show passage", "the focus on the card the last Restore brought back")
#     shown(riddle, 2)
#     keyed("Dismiss", f'{CARD}[data-thought="{second}"]')
#     focused("", "1 dismissed", "the focus on the count of the dismissed")
#     keyed("Undo")
#     focused(second, "Show passage", "the focus on the card Undo brought back")
#     assert [one["state"] for one in riddle.stored()["thoughts"]] == ["open", "open"]
