"""The thought cards of a riddle note in a real Chrome, while the page changes under the owner: the
keyboard stays where it is as cards arrive, a card that grows moves the others without an error, the
cards follow a note that grows, and a second click on one button is a press."""

import json

import pytest
from browser_support import wait_for
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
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


@pytest.mark.parametrize("width", [1280])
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
    press(riddle, "Show")
    riddle.wait(f'!!document.querySelector(\'{CARD}[data-thought="{folded}"] .rd-line\')', "the folded card's messages")
    next_top = f'document.querySelector(\'{CARD}[data-thought="{under[0]}"]\').getBoundingClientRect().top + scrollY'
    riddle.wait(f"{next_top} > {before[str(under[0])] + 40}", "the card under the one that grew to move down")
    # Some frames more: a loop of the size watcher would be told to the window in one of them.
    riddle.js(FRAMES)
    riddle.wait("window.frames >= 5", "five frames of the page")
    after = tops(riddle)
    assert after[str(folded)] == before[str(folded)]
    grown = after[str(under[0])] - before[str(under[0])]
    assert [after[str(one)] - before[str(one)] for one in under] == [grown] * 3, "each card under the one that grew moved down as far"
    assert abs(riddle.js("document.body.getBoundingClientRect().height") - high - grown) < 1, "the page is as much longer as its column"
    # A loop of the size watcher is told to the window as an error, not thrown.
    assert riddle.js("window.errors") == []



def test_the_cards_move_with_their_passage_when_the_note_grows_beside_a_longer_column_of_cards(riddle):
    made = [riddle.say({"text": text, "quote": CACHE})["thought"] for text in ("Per query.", "Per user costs memory.", "Neither, at first.", "Measure the hit rate.")]
    riddle.open(1280, 900)
    shown(riddle, 4)
    # The column of cards ends under the note, so the page is as long as the column: it stays so when the note grows.
    high = riddle.js("document.body.getBoundingClientRect().height")
    assert high > riddle.js('document.querySelector(".av-doc").getBoundingClientRect().bottom + scrollY') + 150
    # Where the passage starts down the page, measured on a range made here and not by the page's own script.
    passage = f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) {{
        const at = walk.currentNode.data.indexOf({json.dumps(CACHE)});
        if (at < 0) continue;
        const range = document.createRange();
        range.setStart(walk.currentNode, at);
        range.setEnd(walk.currentNode, at + 5);
        return range.getClientRects()[0].top + scrollY;
      }}
      return null;
    }})()"""
    before, was = tops(riddle), riddle.js(passage)
    # What an image of the note does when it loads late: the note's heading takes room it did not have.
    riddle.js('(document.querySelector(".av-doc h1").style.paddingBottom = "100px", true)')
    lower = riddle.js(passage) - was
    assert lower > 80, "the passage stands lower"
    first = f'document.querySelector(\'{CARD}[data-thought="{made[0]}"]\').getBoundingClientRect().top + scrollY'
    riddle.wait(f"Math.abs({first} - {before[str(made[0])] + lower}) < 1", "the first card to move down with its passage")
    after = tops(riddle)
    assert [round(after[str(one)] - before[str(one)] - lower) for one in made] == [0] * 4, "each card moved as far as the passage"
    assert abs(riddle.js("document.body.getBoundingClientRect().height") - high - lower) < 1, "the page is as much longer as its column"



def test_resolve_and_then_reopen_of_one_card_at_once_are_two_presses(riddle):
    riddle.say({"text": "Only on a sorted list.", "quote": BINARY})
    riddle.open()
    shown(riddle, 1)
    state = lambda: riddle.stored()["thoughts"][0]["state"]
    riddle.js('(window.clicks = [], document.addEventListener("click", (click) => window.clicks.push([click.detail, click.target.textContent]), true), true)')
    press(riddle, "Resolve")
    riddle.wait(f'document.querySelector("{CARD} button").textContent === "Reopen"', "the card to fold, its button named Reopen")
    assert state() == "resolved"
    # The driver's `dblclick` is one click that the browser counts 2, as it does the second click of a
    # double click: here on the same button, which the first click gave its other name.
    riddle.page("dblclick", f"{CARD} button:nth-of-type(1)")
    wait_for(lambda: state() == "open", "the second click to reopen the thought")
    # The count the browser gives a click is a timing detail (it resets once the two clicks are apart
    # in time); what matters here is that both presses landed, each naming the button it found.
    assert [text for _, text in riddle.js("window.clicks")] == ["Resolve", "Reopen"]
    riddle.wait(f'[...document.querySelectorAll("{CARD} button")].map((button) => button.textContent).join() === "Show passage,Reply,Resolve,Dismiss"', "the card open again")

