"""The message bar of a riddle note's page beside the rest of the page, in a real Chrome: a Send's outcome
takes the place of an older line, and the bar, grown with drafts, leaves the margin's cards in reach."""


import json

import pytest
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

FIELD = "#rd-field"
ADD = "#rd-bar .rd-bar-add"
SEND = '#rd-bar [data-variant="primary"]'
UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice."
NO_ANSWER = '(window.fetch = () => Promise.reject(new TypeError("down")), true)'


def opened(riddle, width=1280, height=800):
    riddle.open(width, height)
    riddle.wait("riddlePage.store.get().setup !== null", "the note's thoughts to be read")


def add(riddle, text):
    riddle.page("fill", FIELD, text)
    riddle.page("click", ADD)


def line(riddle, role):
    """The words of the bar's alert or status line, "" when it is not shown."""
    return riddle.js(f'[...document.querySelectorAll(\'#rd-bar [role="{role}"]\')].map((part) => part.textContent).join("")')


def test_a_send_that_got_no_answer_takes_the_place_of_an_older_status(riddle):
    opened(riddle)
    riddle.page("find", "role", "button", "click", "--name", "Export", "--exact")
    riddle.wait('document.querySelectorAll("[role=menu] [role=menuitem]").length === 4', "the export menu")
    riddle.page("find", "role", "menuitem", "click", "--name", "Copy as Markdown, with thoughts", "--exact")
    riddle.wait('!!document.querySelector(\'#rd-bar [role="status"]\')?.textContent', "the copy status to render")
    assert riddle.js(
        """({
            status: document.querySelector('#rd-bar [role="status"]').textContent,
            fetched: performance.getEntriesByType("resource").some((read) => read.name.endsWith("export?thoughts=1")),
            closed: !document.querySelector("[role=menu]"),
        })"""
    ) in [
        {"status": "Copied.", "fetched": True, "closed": True},
        {"status": "Could not copy: the browser refused the clipboard.", "fetched": True, "closed": True},
    ]

    add(riddle, "This one meets a server error.")
    riddle.js(NO_ANSWER)
    riddle.page("click", SEND)
    riddle.wait('riddlePage.store.get().alert !== ""', "the page to say no answer came")
    assert line(riddle, "alert") == UNANSWERED
    # The copy was said before this Send: the bar says what came of the Send alone.
    assert line(riddle, "status") == ""


@pytest.mark.slow
def test_the_bar_grown_with_drafts_leaves_a_cards_buttons_in_reach(riddle):
    answer = "Not yet: the second paragraph is wrong.\nBinary search needs a sorted list.\nThe raw results are not sorted."
    riddle.say({"text": answer})
    opened(riddle)
    riddle.wait('document.querySelectorAll("#rd-margin .rd-card .rd-acts button").length > 0', "the card's buttons")
    for number in range(1, 3):
        add(riddle, f"Draft {number}, long enough to take a row of the bar of its own when it is listed there")
    riddle.js(NO_ANSWER)
    riddle.page("click", SEND)
    riddle.wait('riddlePage.store.get().alert !== ""', "the page to say no answer came")
    # The page placed again for the taller bar: scrolled to its end, no button of the card is under it.
    riddle.js("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))")
    covered = riddle.js(
        """(() => {
          scrollTo(0, document.documentElement.scrollHeight);
          const top = document.querySelector("#rd-bar").getBoundingClientRect().top;
          return [...document.querySelectorAll("#rd-margin .rd-card .rd-acts button")]
            .filter((button) => button.getBoundingClientRect().bottom > top).map((button) => button.textContent);
        })()"""
    )
    assert covered == [], json.dumps(covered)
