"""The whole riddle page in a real Chrome, every view together: the owner selects a passage, asks, sends;
the agent answers through the API with a drawing; the answer shows beside the passage without a reload."""

import json
import os

import pytest
from riddle_browser_support import AGENT_BROWSER, DRAWING

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

WORDS = "the inverted index answers a two-word query"
STORE = "riddlePage.store.get()"
# A folder to leave pictures of the page in, for a person to look at; none are taken without it.
SHOTS = os.environ.get("RIDDLE_SHOTS", "")


def select(riddle, words):
    """Select `words` of the note and release the mouse on them, as a drag over them ends."""
    done = riddle.js(f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {{
        const at = node.data.indexOf({json.dumps(words)})
        if (at < 0) continue
        const range = document.createRange()
        range.setStart(node, at)
        range.setEnd(node, at + {len(words)})
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        node.parentElement.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
        return true
      }}
      return false
    }})()""")
    assert done


def shot(riddle, name):
    if SHOTS:
        riddle.page("screenshot", os.path.join(SHOTS, f"{name}.png"))


def test_a_question_on_a_passage_is_asked_sent_and_answered_beside_it(riddle):
    riddle.open(1280, 900)
    select(riddle, WORDS)
    riddle.wait('document.querySelectorAll("#rd-menu [role=toolbar] button").length === 3', "the menu's three buttons")
    shot(riddle, "wide-menu")
    riddle.page("click", "#rd-menu [role=toolbar] button:nth-of-type(2)")  # Ask
    riddle.wait(f'{STORE}.target.kind === "passage"', "the bar to be on the passage")
    assert riddle.js("document.activeElement.id") == "rd-field"
    assert WORDS[:20] in riddle.js('document.querySelector("#rd-bar").innerText')

    riddle.page("type", "#rd-field", "How does it answer two words at once?")
    riddle.page("click", '#rd-bar button[data-variant="primary"]')
    riddle.wait('document.querySelectorAll(".rd-card").length === 1', "the owner's card")
    card = riddle.js('document.querySelector(".rd-card").innerText')
    assert "You" in card and "How does it answer two words at once?" in card and "Waiting — no agent connected" in card
    waiting = [m for t in riddle.stored()["thoughts"] for m in t["messages"] if m.get("waiting")]
    assert [m["text"] for m in waiting] == ["How does it answer two words at once?"]
    assert riddle.js(f"{STORE}.drafts") == [] and riddle.js('document.querySelector("#rd-field").value') == ""
    assert riddle.js('document.querySelectorAll(".rd-mark").length') >= 1

    # The agent answers that request, with a drawing; the page hears it with no reload.
    riddle.js("window.sameDocument = true")
    said = riddle.say({"text": "It crosses the two words' lists.", "sketch": {"kind": "drawing", "svg": DRAWING}}, waiting[0]["request"])
    assert said["ok"] is True
    riddle.wait('document.querySelector(".rd-card .rd-last").textContent.includes("It crosses the two words")', "riddle's answer in the card")
    card = riddle.js('document.querySelector(".rd-card").textContent')
    assert "riddle" in card and "Waiting" not in card
    # The drawing is read in the thread pane the cell opens, not in the collapsed cell.
    riddle.js('document.querySelector(".rd-card .rd-cell-open").click()')
    riddle.wait('[...document.querySelectorAll("#rd-thread-pane img")].some((img) => img.naturalWidth > 0)', "the drawing's first step")
    assert "Each word has a list of notes." in riddle.js('document.querySelector("#rd-thread-pane").innerText')
    assert riddle.js("window.sameDocument") is True
    assert riddle.js('document.querySelectorAll("#rd-thread-pane svg, #rd-thread-pane script").length') == 0
    shot(riddle, "wide-light")
    riddle.page("set", "media", "dark")
    shot(riddle, "wide-dark")

    # Narrow: the card follows the note, and nothing is wider than the window.
    riddle.page("press", "Escape")
    riddle.page("set", "viewport", "375", "800")
    riddle.wait("document.documentElement.scrollWidth <= innerWidth", "nothing wider than a narrow window")
    note_bottom = riddle.js('document.querySelector(".av-doc").getBoundingClientRect().bottom')
    assert riddle.js('document.querySelector(".rd-card").getBoundingClientRect().top') >= note_bottom - 1
    shot(riddle, "narrow-dark")
    riddle.page("set", "media", "light")
    shot(riddle, "narrow-light")
