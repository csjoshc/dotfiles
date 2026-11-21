"""The thought cards of a riddle note in a real Chrome, while the page changes under the owner: the
keyboard stays where it is as cards arrive, and a card that grows moves the others without an error."""

import json

import pytest
from browser_support import AGENT_BROWSER

pytest_plugins = ("browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

CARD = "#rd-margin .rd-card"
ORDER = f'[...document.querySelectorAll("{CARD}")].map((card) => Number(card.dataset.thought))'
P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
CACHE = "cache results per query or per user"


# Counts the frames the page draws from now on, so a test can wait for some to pass.
FRAMES = "(window.frames = 0, requestAnimationFrame(function next() { window.frames += 1; requestAnimationFrame(next); }), true)"


def shown(riddle, count):
    riddle.wait(f'document.querySelectorAll("{CARD}").length === {count}', f"{count} cards in the margin")


def tops(riddle):
    """Where each card starts down the page, by its thought."""
    return riddle.js(f'Object.fromEntries([...document.querySelectorAll("{CARD}")].map((card) => [card.dataset.thought, card.getBoundingClientRect().top + scrollY]))')


def press(riddle, label):
    """A real click on the margin's one button of that name, by where it is."""
    [middle] = riddle.js(
        f'[...document.querySelectorAll("#rd-margin button")].filter((button) => button.textContent === {json.dumps(label)})'
        '.map((button) => (button.scrollIntoView({block: "center"}), button.getBoundingClientRect()))'
        ".map((box) => [box.left + box.width / 2, box.top + box.height / 2])"
    )
    riddle.page("mouse", "move", *(str(round(at)) for at in middle))
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")


@pytest.mark.parametrize("width", [1280, 375])
def test_the_keyboard_stays_on_its_button_when_a_thought_arrives_on_a_passage_above_its_card(riddle, width):
    upper = riddle.say({"text": "By how much at p99?", "quote": P50})["thought"]
    lower = riddle.say({"text": "Per query, then.", "quote": CACHE})["thought"]
    riddle.open(width, 900)
    shown(riddle, 2)
    riddle.wait("riddlePage.store.get().agentConnected !== null", "the page's event stream")
    # The keyboard is on Reply of the lower card. Each time it leaves that button or comes to it again
    # is counted: a card that is moved in the page loses the focus, and is given it back.
    riddle.js(
        f'(window.held = [...document.querySelectorAll(\'{CARD}[data-thought="{lower}"] button\')].find((button) => button.textContent === "Reply"),'
        ' held.focus(), window.left = 0, ["blur", "focus"].forEach((name) => held.addEventListener(name, () => { window.left += 1; })), true)'
    )
    scrolled = riddle.js("scrollY")
    between = riddle.say({"text": "Only on a sorted list.", "quote": BINARY})["thought"]
    riddle.wait(f"JSON.stringify({ORDER}) === JSON.stringify([{upper}, {between}, {lower}])", "the new card between the two")
    assert riddle.js("held.isConnected && document.activeElement === held") is True, "the keyboard is where it was"
    assert riddle.js("scrollY") == scrolled, "and the page was not scrolled for it"
    assert riddle.js("window.left") == 0, "the button never gave the keyboard up: a screen reader does not say it again"


def test_a_card_that_grows_moves_the_cards_under_it_and_the_window_raises_no_error(riddle):
    # Four cards beside the note's last paragraph: their column is longer than the note, so the page is
    # kept as long as the column. The first is resolved, which folds it until Show.
    folded = riddle.say({"text": "Per query: the same words are asked by many. " * 6, "quote": CACHE})["thought"]
    riddle.resolve(folded)
    under = [riddle.say({"text": text, "quote": CACHE})["thought"] for text in ("Per user costs memory.", "Neither, at first.", "Measure the hit rate.")]
    riddle.open(1280, 900)
    shown(riddle, 4)
    riddle.js('(window.errors = [], addEventListener("error", (event) => { window.errors.push(event.message); }), true)')
    before = tops(riddle)
    high = riddle.js("document.body.getBoundingClientRect().height")
    riddle.js(FRAMES)
    press(riddle, "Show")
    riddle.wait(f'!!document.querySelector(\'{CARD}[data-thought="{folded}"] .rd-line\')', "the folded card's messages")
    riddle.wait("window.frames >= 5", "the page to draw the cards where they stand now")
    after = tops(riddle)
    assert after[str(folded)] == before[str(folded)]
    grown = after[str(under[0])] - before[str(under[0])]
    assert grown > 40, "the card under the one that grew moved down"
    assert [after[str(one)] - before[str(one)] for one in under] == [grown] * 3, "and so did each card under that"
    assert riddle.js("document.body.getBoundingClientRect().height") == high + grown, "the page is as much longer as its column"
    # A loop of the size watcher is told to the window as an error, not thrown.
    assert riddle.js("window.errors") == []
