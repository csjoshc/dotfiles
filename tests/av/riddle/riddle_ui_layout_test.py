"""How a riddle note's page looks on a desktop window, in a real Chrome: the message bar's row lines up and
covers no card, an empty status line draws no box, the field says what to type, a card's buttons keep to
one row, a card on the whole note stands at the top of the margin, and a chart's words are 12 px at least."""

import json

import pytest
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

FIELD = "#rd-field"
ADD = "#rd-bar .rd-bar-add"
SEND = '#rd-bar [data-variant="primary"]'
CARD = "#rd-margin .rd-card"
P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
CHART = {
    "kind": "chart", "type": "bar", "unit": "ms", "title": "p50 latency",
    "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}],
}
# Two frames: the page has placed its parts again for what changed.
SETTLED = "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))"


def opened(riddle, cards=0):
    riddle.open(1280, 800)
    riddle.wait("riddlePage.store.get().setup !== null", "the note's thoughts to be read")
    riddle.wait(f'document.querySelectorAll("{CARD}").length === {cards}', f"{cards} cards")
    riddle.js(SETTLED)


def box(riddle, selector):
    return riddle.js(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); return [r.top, r.bottom, r.height]; }})()")


def test_the_field_is_as_tall_as_add_and_send_and_grows_upward_inside_the_bar(riddle):
    opened(riddle)
    riddle.page("focus", FIELD)
    field, add, send = box(riddle, FIELD), box(riddle, ADD), box(riddle, SEND)
    assert field == add == send, (field, add, send)

    riddle.page("fill", FIELD, "one\ntwo\nthree\nfour")
    riddle.js(SETTLED)
    field, add, bar = box(riddle, FIELD), box(riddle, ADD), box(riddle, "#rd-bar")
    assert field[2] > add[2] and field[1] == add[1], (field, add)
    assert bar[0] < field[0] and field[1] < bar[1], (field, bar)


def test_the_field_border_is_the_field_edge_colour(riddle):
    opened(riddle)
    edge = riddle.js(
        """(() => {
          document.documentElement.style.setProperty("--field-edge", "rgb(1, 2, 3)");
          return getComputedStyle(document.querySelector("#rd-field")).borderTopColor;
        })()"""
    )
    assert edge == "rgb(1, 2, 3)"



def test_an_empty_status_line_under_the_bar_draws_no_box(riddle):
    opened(riddle)
    drawn = riddle.js(
        """(() => {
          const line = document.querySelector("#rd-bar [role=status]");
          const look = getComputedStyle(line);
          return [line.textContent, line.getBoundingClientRect().height <= 1, look.borderTopWidth];
        })()"""
    )
    assert drawn == ["", True, "0px"]



def test_the_field_says_what_to_type_and_add_and_the_chip_say_what_they_do(riddle):
    opened(riddle)
    said = riddle.js(
        f"""[document.querySelector("{FIELD}").placeholder, document.querySelector("{ADD}").title,
             document.querySelector("#rd-bar .rd-bar-chip").title]"""
    )
    assert said == [
        "Ask about the note, or select a passage first",
        "Add to drafts: keep this message, and Send sends every draft at once",
        "What your message is about. Select words in the note, or press Reply on a card, to change it.",
    ]



def test_a_cards_buttons_keep_to_one_row(riddle):
    riddle.say({"text": "Is it the median?", "quote": P50})
    opened(riddle, cards=1)
    tops = riddle.js(f'[...document.querySelectorAll("{CARD} .rd-acts button")].map((b) => [b.textContent, b.getBoundingClientRect().top])')
    assert [name for name, _ in tops] == ["show", "Reply", "Resolve", "Dismiss"]
    assert len({top for _, top in tops}) == 1, tops



def test_a_card_on_the_whole_note_stands_at_the_top_of_the_margin(riddle):
    riddle.say({"text": "Is it the median?", "quote": BINARY})
    riddle.say({"text": "Does the title promise too much?"})
    opened(riddle, cards=2)
    placed = riddle.js(
        f"""(() => {{
          const cards = [...document.querySelectorAll("{CARD}")];
          return {{
            order: cards.map((card) => card.querySelector(".rd-about").textContent),
            tops: cards.map((card) => card.getBoundingClientRect().top),
            passage: document.querySelector(".rd-mark")?.getBoundingClientRect().top,
          }};
        }})()"""
    )
    assert placed["order"] == ["About the whole note", f"About “{BINARY}”"]
    whole, passage_card = placed["tops"]
    # The whole note's card is above the passage's, which still stands level with its words.
    assert whole < passage_card and abs(passage_card - placed["passage"]) < 2, placed



def test_no_card_or_button_tabbed_to_is_left_under_the_bar(riddle):
    for number in range(1, 9):
        riddle.say({"text": f"Thought {number}"})
    opened(riddle, cards=8)
    riddle.js("scrollTo(0, document.documentElement.scrollHeight)")
    riddle.js(SETTLED)
    under = riddle.js(
        f"""(() => {{
          const top = document.querySelector("#rd-bar").getBoundingClientRect().top;
          return [...document.querySelectorAll("{CARD}, #rd-margin .rd-gone")].filter((part) => part.getBoundingClientRect().bottom > top).length;
        }})()"""
    )
    assert under == 0
    riddle.js("scrollTo(0, 0)")
    hidden = []
    for _ in range(8 * 3):
        riddle.page("press", "Tab")
        at = riddle.js(
            """(() => {
              const el = document.activeElement;
              if (!el.closest("#rd-margin")) return null;
              return el.getBoundingClientRect().bottom > document.querySelector("#rd-bar").getBoundingClientRect().top ? el.textContent : null;
            })()"""
        )
        if at:
            hidden.append(at)
    assert hidden == []



def test_a_charts_words_are_twelve_pixels_at_least(riddle):
    riddle.say({"text": "The median moved.", "sketch": CHART})
    opened(riddle, cards=1)
    # The sketch is read in the thread pane the cell opens, not in the collapsed cell.
    riddle.js('(document.querySelector(".rd-card .rd-cell-open").click(), true)')
    riddle.wait('!!document.querySelector("#rd-thread-pane .rd-chart text")', "the chart in the pane")
    sizes = riddle.js(
        """[...document.querySelectorAll("#rd-thread-pane .rd-chart text")].map((text) =>
             parseFloat(getComputedStyle(text).fontSize) * text.getScreenCTM().a)"""
    )
    assert sizes and min(sizes) >= 12, sizes


