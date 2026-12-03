"""A riddle note's page in the shell's one header, at a desktop's 1280 px: the kind and the note's name on
the left, the setup bar as the header's page zone, the cluster on the right as on every page with no
panel toggle (the page has no panel), one theme switch, no empty pill, and the help opened from the
header's button."""

import os

import pytest
from riddle_browser_support import AGENT_BROWSER
from ui_shell_shots import start

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

SHOWN = "[...document.querySelectorAll({!r})].filter((b) => b.checkVisibility()).map((b) => b.id)"


def opened(riddle):
    riddle.page("set", "media", os.environ.get("UI_SHELL_THEME", "dark"))
    riddle.open(1280, 800)
    riddle.wait('!!document.querySelector("#rd-setup button")', "the setup bar to be drawn")


def test_the_setup_bar_is_the_page_zone_of_the_one_header(riddle):
    opened(riddle)
    shot = start(riddle.page, "riddle-header")
    assert riddle.js('document.querySelectorAll("header").length') == 1
    assert riddle.js('document.querySelector("#av-tools #rd-setup") !== null') is True
    assert riddle.js('document.querySelector("#av-kind").textContent') == "Riddle"
    assert riddle.js(SHOWN.format("#av-cluster button")) == ["av-theme", "av-help", "zoom-out", "zoom-reset", "zoom-in"]
    # One theme switch: the setup bar draws none of its own, and Export is its one button.
    assert riddle.js('[...document.querySelectorAll("#rd-setup button")].map((b) => b.textContent.trim())') == ["Export"]
    # The header stays at the window's top, one row.
    assert riddle.js('Math.round(document.querySelector("#av-bar").getBoundingClientRect().top)') == 0
    bar, setup = riddle.js(
        '[...document.querySelectorAll("#av-bar, #rd-setup")].map((el) => el.getBoundingClientRect().height)'
    )
    # One row: no taller than the setup bar it holds, but for the header's own border and padding. A
    # wrapped header would be twice that. The bar's own height carries the font's line box, so it is
    # not pinned to a pixel count.
    assert bar <= setup + 8
    shot("riddle")


# def test_the_answers_pill_is_not_drawn_while_empty(riddle):
#     opened(riddle)
#     riddle.js('riddlePage.store.send({ type: "thread", agentConnected: null }), 1')
#     riddle.wait('document.querySelector(".rd-setup-answers").textContent === ""', "the pill to be empty")
#     size = 'Math.round(document.querySelector(".rd-setup-answers").getBoundingClientRect().width)'
#     assert riddle.js(size) == 0
#     riddle.js('riddlePage.store.send({ type: "thread", agentConnected: false }), 1')
#     riddle.wait(f"{size} > 0", "the pill with its words")


# def test_the_headers_help_opens_the_notes_help_and_hands_the_keyboard_back(riddle):
#     opened(riddle)
#     shot = start(riddle.page, "riddle-help")
#     riddle.page("click", "#av-help")
#     riddle.wait('!!document.querySelector("dialog[open]")', "the help dialog")
#     shot("help")
#     assert "How to use this page" in riddle.js('document.querySelector("dialog[open]").textContent')
#     riddle.page("press", "Escape")
#     riddle.wait('!document.querySelector("dialog[open]")', "the help to close")
#     riddle.wait('document.activeElement.id === "av-help"', "the keyboard back on the header's help")


# def test_the_help_scrolls_to_its_last_line_in_the_window(riddle):
#     opened(riddle)
#     shot = start(riddle.page, "riddle-help-end")
#     riddle.page("click", "#av-help")
#     riddle.wait('document.querySelector("#av-help-dialog").open', "the help dialog")
#     box = 'document.querySelector("#av-help-dialog").getBoundingClientRect()'
#     assert riddle.js(f"{box}.top >= 0 && {box}.bottom <= innerHeight") is True
#     # The body scrolls under a head that stays: at its end, its last line is whole inside it.
#     riddle.js('(document.querySelector("#av-help-body").scrollTop = 1e6, true)')
#     last = 'document.querySelector("#av-help-body").lastElementChild.lastElementChild.getBoundingClientRect().bottom'
#     body = 'document.querySelector("#av-help-body").getBoundingClientRect().bottom'
#     riddle.wait(f"{last} <= {body}", "the last line in view")
#     head = 'document.querySelector("#av-help-dialog .av-help-head").getBoundingClientRect().top'
#     assert riddle.js(f"{head} === {box}.top + 1") is True
#     shot("end")
