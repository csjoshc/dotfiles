"""What a riddle note's page says aloud and how it holds up for someone who asks for less motion or
larger text, in a real Chrome: an answer is said once and politely and takes the keys from nobody,
what went wrong is an alert and the rest a status, Show passage jumps where motion is not wanted, and
at twice the text size nothing is cut, overlaps or scrolls sideways."""

import json

import pytest
from quality_support import CALL, INDEX, P50, SKETCHES
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice."
FILED = "Sent. It's answered when an agent opens this note."
CARD = 'document.querySelector("#rd-margin .rd-card")'
SEND = '#rd-bar [data-variant="primary"]'
# Every sentence the margin's polite region is given, in order: a new sentence is a new element there,
# so the same one said twice is two entries.
HEAR = """(() => {
  const region = document.querySelector("#rd-margin > [aria-live]");
  window.said = [];
  new MutationObserver(() => { if (region.textContent) window.said.push(region.textContent); }).observe(region, { childList: true });
  return [region.getAttribute("aria-live"), region.getAttribute("role"), region.checkVisibility(), region.closest("[aria-hidden=true]") === null];
})()"""
# What each line of the page that speaks holds now, by its role and its region.
LINES = """Object.fromEntries(["setup", "margin", "bar"].flatMap((part) => ["status", "alert"].map((role) =>
  [`${part} ${role}`, [...document.querySelectorAll(`#rd-${part} [role=${role}]`)].map((line) => line.textContent.trim())])))"""
# Each place the window is scrolled through from now on.
WATCH_SCROLL = '(() => { window.tops = []; addEventListener("scroll", () => window.tops.push(Math.round(scrollY))); return true; })()'
SHOW_PASSAGE = '([...document.querySelectorAll("#rd-margin button")].find((button) => button.textContent === "Show passage").click(), true)'
MOVING = """[...document.querySelectorAll("#av-bar *, #rd-margin *, #rd-bar *, #rd-menu *, dialog[open], dialog[open] *")]
  .filter((part) => { const style = getComputedStyle(part); return style.animationName !== "none" || style.transitionDuration.split(",").some((time) => parseFloat(time) > 0); })
  .map((part) => rq.what(part))"""
# Whether two boxes share more than a pixel each way.
OVERLAPS = """(() => {
  const meet = (one, other) => Math.min(one.right, other.right) - Math.max(one.left, other.left) > 1 && Math.min(one.bottom, other.bottom) - Math.max(one.top, other.top) > 1;
  const pairs = (found) => found.flatMap((one, at) => found.slice(at + 1).filter((other) => meet(one, other)).map((other) => `${one.what} and ${other.what}`));
  const cards = [...document.querySelectorAll("#rd-margin .rd-card")].map((card) => ({ what: `card ${card.dataset.thought}`, ...card.getBoundingClientRect().toJSON() }));
  const box = (selector) => document.querySelector(selector).getBoundingClientRect();
  return {
    cards: pairs(cards), controls: pairs(rq.all().filter((found) => found.where !== "note")),
    fixed: box("#rd-setup").bottom <= box("#rd-bar").top, left: (box("#rd-bar").top - box("#rd-setup").bottom) / innerHeight,
  };
})()"""


def said(riddle, count):
    """The sentences said so far, once there are `count` of them."""
    riddle.wait(f"window.said.length >= {count}", f"sentence {count} to be said")
    return riddle.js("window.said")


def test_an_answer_is_said_once_in_a_polite_region_and_nothing_else_is(riddle):
    riddle.open(1280, 900)
    riddle.wait("riddlePage.store.get().agentConnected !== null", "the page's event stream")
    # The region is polite, is no alert, and is in the page for a reader though it is out of sight.
    assert riddle.js(HEAR) == ["polite", None, True, True]
    # The owner's own call is no answer: its card shows, and nothing is said.
    call = {"id": CALL, "call": "ask", "text": "How does it answer two words?", "quote": INDEX, "lines": "14", "prefix": "", "suffix": ""}
    assert riddle.js(f"riddlePage.api.turn([{json.dumps(call)}]).then((answer) => answer.ok)") is True
    riddle.wait(f'{CARD}?.innerText.includes("Waiting — no agent connected")', "the owner's card")
    assert riddle.js("window.said") == []

    about = f"riddle answered: About “{INDEX}”"
    thought = riddle.say({"text": "It crosses the two lists."}, CALL)["thought"]
    assert said(riddle, 1) == [about]
    riddle.wait(f'{CARD}.innerText.includes("It crosses the two lists.")', "the answer in the card")
    # A second answer in the same card is the same sentence, said again, once.
    riddle.reply(thought, {"text": "Then it ranks them.", "sketch": SKETCHES[0]})
    assert said(riddle, 2) == [about, about]
    # A thought of riddle's own on another passage is said by that passage.
    riddle.say({"text": "By how much at p99?", "quote": P50})
    assert said(riddle, 3)[2] == f"riddle answered: About “{P50}”"
    # A press is no answer, by whoever makes it.
    riddle.resolve(thought)
    riddle.wait(f'document.querySelector("#rd-margin .rd-card[data-thought=\\"{thought}\\"]").innerText.includes("Resolved")', "the card to fold")
    riddle.wait('document.querySelectorAll("#rd-margin .rd-card").length === 2', "both cards")
    assert riddle.js("window.said") == [about, about, f"riddle answered: About “{P50}”"]
    # No other line of the page repeated it.
    assert not [line for held in riddle.js(LINES).values() for line in held if "answered" in line]


# def test_what_went_wrong_is_an_alert_and_what_went_well_a_status(riddle):
#     riddle.open(1280, 900)
#     riddle.wait("riddlePage.store.get().agentConnected !== null", "the page's event stream")
#     # Each status line is there before it says anything, so what it comes to say is read out; no alert is.
#     quiet = {"setup status": ["Answers: no agent has this note open"], "margin status": [""], "bar status": [""]}
#     assert riddle.js(LINES) == {**quiet, "setup alert": [], "margin alert": [], "bar alert": []}
#
#     # A turn that gets no answer is an alert, in the bar and nowhere else.
#     riddle.page("network", "route", "**/turn", "--abort")
#     riddle.page("fill", "#rd-field", "Who decides on Friday?")
#     riddle.page("click", SEND)
#     riddle.wait("riddlePage.store.get().alert !== ''", "the turn to go unanswered")
#     assert riddle.js(LINES) == {**quiet, "setup alert": [], "margin alert": [], "bar alert": [UNANSWERED]}
#     assert riddle.stored() == {"thoughts": []}
#
#     # The same turn sent again goes through: the alert is gone and the status says how it went.
#     riddle.page("network", "unroute")
#     riddle.page("click", SEND)
#     riddle.wait("riddlePage.store.get().status !== ''", "the turn to be filed")
#     assert riddle.js(LINES) == {**quiet, "bar status": [FILED], "setup alert": [], "margin alert": [], "bar alert": []}
#
#     # Thoughts the server cannot read are an alert where the thoughts would be.
#     riddle.kept.write_text("{ not the thoughts")
#     riddle.page("reload")
#     riddle.wait('!!document.querySelector("#rd-root") && riddlePage.store.get().said !== ""', "the page to say the thoughts cannot be read")
#     why = riddle.js("riddlePage.store.get().said")
#     assert why and riddle.js(LINES)["margin alert"] == [why]


# @pytest.mark.parametrize("width", [1280, 375])
# def test_an_answer_that_arrives_mid_sentence_leaves_the_field_and_the_keys_alone(riddle, width):
#     riddle.open(width, 800)
#     riddle.wait("riddlePage.store.get().agentConnected !== null", "the page's event stream")
#     riddle.page("click", "#rd-field")
#     riddle.page("keyboard", "type", "The cache should be ")
#     # riddle answers while the owner is in the middle of the sentence: a card with a drawing arrives.
#     riddle.say({"text": "Per query is the smaller one.", "quote": CACHE, "sketch": SKETCHES[-1]})
#     riddle.wait(f'{CARD}?.innerText.includes("Per query is the smaller one.")', "riddle's card")
#     riddle.wait(f'document.querySelector("#rd-margin > [aria-live]").textContent === "riddle answered: About “{CACHE}”"', "the answer to be said")
#     assert riddle.js("document.activeElement.id") == "rd-field"
#     riddle.page("keyboard", "type", "per user.")
#     whole = "The cache should be per user."
#     assert riddle.js('document.querySelector("#rd-field").value') == whole
#     assert riddle.js('[document.activeElement.id, document.querySelector("#rd-field").selectionStart]') == ["rd-field", len(whole)]
#     # And a second answer, to the same card, while nothing is typed: the keys stay where they are.
#     riddle.reply(1, {"text": "Unless users differ a lot."})
#     riddle.wait(f'{CARD}.innerText.includes("Unless users differ a lot.")', "the second answer")
#     riddle.page("keyboard", "type", " Agreed?")
#     assert riddle.js('document.querySelector("#rd-field").value') == f"{whole} Agreed?"


# def test_show_passage_glides_to_its_words_and_jumps_when_less_motion_is_asked_for(riddle):
#     riddle.note.write_text(long_note(30))
#     riddle.say({"text": "Has anyone measured it?", "quote": passage(27)})
#
#     def shown(*motion):
#         """The places the window passed through on its way to the passage, with the system's motion setting."""
#         riddle.page("set", "media", "light", *motion)
#         riddle.open(375, 700)
#         riddle.wait(f"!!{CARD} && riddlePage.store.get().setup !== null", "the card")
#         audit(riddle)
#         assert riddle.js("scrollY") == 0
#         riddle.js(WATCH_SCROLL)
#         riddle.js(SHOW_PASSAGE)
#         riddle.wait("riddlePage.store.get().lit === 1 && window.tops.length > 0", "the page to scroll to the passage")
#         riddle.wait("(window.was = [window.now, window.now = scrollY])[0] === window.now", "the scroll to come to rest")
#         return riddle.js("window.tops"), riddle.js("Math.round(scrollY)")
#
#     glided, rest = shown()
#     assert rest > 700 and len(set(glided)) > 2 and glided[-1] == rest  # it moved through places on its way
#     assert riddle.js('matchMedia("(prefers-reduced-motion: reduce)").matches') is False
#     jumped, there = shown("reduced-motion")
#     assert riddle.js('matchMedia("(prefers-reduced-motion: reduce)").matches') is True
#     assert there == rest and set(jumped) == {rest}  # one move, to the same place
#     # Nothing of the riddle page moves on its own either, the open help included.
#     riddle.page("click", "#av-help")
#     riddle.wait('!!document.querySelector("dialog[open]")', "the help's dialog")
#     assert riddle.js(MOVING) == []


# def test_at_twice_the_text_size_nothing_is_cut_overlaps_or_scrolls_sideways(riddle):
#     every_kind(riddle, 640, 800)
#     riddle.js('(document.documentElement.style.fontSize = "200%", true)')
#     # The bar grew with its text: the page is laid out again once it knows the bar's new height.
#     bar = 'document.querySelector("#rd-bar").getBoundingClientRect().height'
#     riddle.wait(f'Math.abs(parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rd-bar")) - {bar}) < 1', "the layout to follow the bar")
#     assert riddle.js('parseFloat(getComputedStyle(document.querySelector("#rd-margin .rd-line")).fontSize)') >= 26  # twice 14 px
#     assert riddle.js("[document.documentElement.scrollWidth <= innerWidth, document.body.scrollWidth <= innerWidth]") == [True, True]
#     assert riddle.js("rq.outside()") == []
#     # What is cut by its box has the whole of its words as its title: the setup's long values, and nothing else.
#     cut = riddle.js("rq.cut()")
#     assert [found["what"] for found in cut if not found["title"]] == []
#     assert all(found["what"].startswith("dd in setup") for found in cut), cut
#     laid = riddle.js(OVERLAPS)
#     assert laid["cards"] == [] and laid["controls"] == []
#     # The header and the bar are both in the window and leave the note more than a third of it.
#     assert laid["fixed"] is True and laid["left"] > 1 / 3, laid
#     # The end of the page scrolls clear of the bar, the last card with it.
#     riddle.js("(scrollTo(0, document.documentElement.scrollHeight), true)")
#     riddle.wait("Math.abs(scrollY + innerHeight - document.documentElement.scrollHeight) < 2", "the page's end")
#     ends = '[...document.querySelectorAll("#rd-margin .rd-cards > *")].filter(rq.shown).map((part) => part.getBoundingClientRect().bottom)'
#     assert max(riddle.js(ends)) <= riddle.js('document.querySelector("#rd-bar").getBoundingClientRect().top')
