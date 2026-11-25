"""The shell's shared controls in a real Chrome: Send, its field and the two lines that say what came of
a send, which are the first controls built on .av-button, .av-field and .av-status (pages.py).

This file is the example for a page with controls of its own. Open that page, then check each control
with the helpers of controls_support.py, which take a selector: `follows` for the tokens it reads from
the root, `shows_keyboard_focus` and `readable`, in each view `each_view` gives."""

import browser_test
import pytest
from avlib import deliver, threads
from browser_test import MARCH, comment_on_row, wait_for
from controls_support import (
    FIELD,
    FOCUS,
    PRIMARY,
    REFUSAL,
    STATUS,
    Driver,
    each_view,
    follows,
    readable,
    shows_keyboard_focus,
)

pytestmark = pytest.mark.e2e
# The server a test starts, the page it binds there and the browser that drives it: browser_test's fixtures.
av_server, chromium, page, show = (
    browser_test.av_server,
    browser_test.chromium,
    browser_test.page,
    browser_test.show,
)
report_page = browser_test.report_page


@pytest.fixture()
def driver(page):
    """The Playwright page under the verb contract the checks and controls_support's helpers take."""
    return Driver(page)

SEND = "#av-form .av-button"
ITS_FIELD = "#av-form .av-field"
REFUSED = "#av-failed"  # the line for what went wrong: an alert
SAID = "#av-note"  # the line for what went right: a status

# Holds the page's posts of a request until `release`, so a send stays under way for as long as a test looks.
HOLD = """(() => {
  const real = window.fetch
  const held = []
  window.fetch = (url, init) => String(url).endsWith("/request")
    ? new Promise((resolve) => held.push(() => resolve(real(url, init))))
    : real(url, init)
  window.heldPosts = () => held.length
  window.release = () => { window.fetch = real; held.splice(0).forEach((go) => go()) }
})()"""
# Leaves the page's posts of a request without an answer, as a server that hangs does: one ends only when the
# page gives it up. The page's wait for an answer is cut to `ms`, and `waits` is how long it meant to wait.
# `answer` gives the page its server back.
STALL = """((ms) => {
  const real = window.fetch
  const timeout = AbortSignal.timeout.bind(AbortSignal)
  AbortSignal.timeout = (meant) => { window.waits = meant; return timeout(ms) }
  window.fetch = (url, init) => String(url).endsWith("/request")
    ? new Promise((_, reject) => init.signal?.addEventListener("abort", () => reject(init.signal.reason)))
    : real(url, init)
  window.answer = () => { window.fetch = real; AbortSignal.timeout = timeout }
})"""


@pytest.fixture()
def shell(show, driver, tmp_path):
    """An HTML page open in its shell: the file it was opened from."""
    # Its own directory: the watcher follows everything beside the page, and tmp_path holds the server's state.
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text("<p>Sales by month</p>")
    driver("open", show(site / "report.html"))
    return site / "report.html"


def send_state(driver):
    """What Send says, and whether it says its action is under way."""
    return driver("get", "text", SEND)["text"], driver("get", "attr", SEND, "aria-busy")["value"]


def test_send_and_its_field_take_their_look_from_the_roots_tokens(driver, shell):
    for view in each_view(driver):
        follows(driver, SEND, PRIMARY, view)
        follows(driver, ITS_FIELD, FIELD, view)
        follows(driver, REFUSED, REFUSAL, view)
        follows(driver, SAID, STATUS, view)


def test_send_shows_where_the_keyboard_is(driver, shell):
    for view in each_view(driver):
        # By the keyboard, as a ring is drawn for: from the field, Tab leads to Send.
        driver("click", ITS_FIELD)
        shows_keyboard_focus(driver, ITS_FIELD, view)
        driver("press", "Tab")
        shows_keyboard_focus(driver, SEND, view)
        follows(driver, SEND, FOCUS, view)
        readable(driver, SEND, view)


def test_a_send_under_way_says_so_and_takes_no_second_press(driver, shell):
    subject = deliver.canonical(str(shell))
    assert send_state(driver) == ("Send", None)
    driver("eval", HOLD)
    driver("fill", ITS_FIELD, "add the totals")
    driver("click", SEND)
    wait_for(lambda: driver("eval", "heldPosts()")["result"] == 1, "the message to be posted")
    # Pending: in the state its style and a screen reader read, and, a moment into the wait, in words.
    # It keeps the focus the click gave it.
    wait_for(lambda: send_state(driver) == ("Sending…", "true"), "Send to say the message is being sent")
    assert driver("eval", f"document.activeElement === document.querySelector({SEND!r})")["result"]
    readable(driver, SEND, "while pending")

    # What is typed meanwhile waits in the box: neither a press nor Enter sends it while the first is out.
    driver("fill", ITS_FIELD, "and the averages")
    driver("click", SEND)
    driver("press", "Enter")  # Send has the focus: Enter presses it
    driver("click", ITS_FIELD)
    driver("press", "Enter")
    assert driver("eval", "heldPosts()")["result"] == 1, "no second post while the first is out"
    assert driver("get", "value", ITS_FIELD)["value"] == "and the averages"
    assert send_state(driver) == ("Sending…", "true")

    # Answered, Send is itself again, one message was filed, and the same press sends the next.
    driver("eval", "release()")
    wait_for(lambda: send_state(driver) == ("Send", None), "Send to be itself again")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals"]
    driver("click", SEND)
    wait_for(lambda: len(threads.Thread(subject).requests) == 2, "the message that waited to be filed")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals", "and the averages"]
    wait_for(lambda: send_state(driver) == ("Send", None), "Send to be itself again")
    assert driver("get", "value", ITS_FIELD)["value"] == ""


def test_a_send_under_way_is_said_in_the_status_line(driver, shell):
    driver("eval", HOLD)
    driver("fill", ITS_FIELD, "add the totals")
    driver("click", SEND)
    # A screen reader reads out a status line's new words, and not a button's new name: the line says what
    # Send says, where it can be read, and nothing is alerted.
    wait_for(lambda: driver("is", "visible", SAID)["visible"], "the status line to say the message is being sent")
    assert driver("get", "text", SAID)["text"] == driver("get", "text", SEND)["text"] == "Sending…"
    assert driver("get", "attr", SAID, "role")["value"] == "status"
    assert driver("is", "visible", REFUSED)["visible"] is False
    readable(driver, SAID, "while a send is under way")

    # Answered, the line goes: nothing says a send is under way once it is over.
    driver("eval", "release()")
    wait_for(lambda: send_state(driver) == ("Send", None), "Send to be itself again")
    assert driver("is", "visible", SAID)["visible"] is False


def test_send_progress_keeps_the_panel_folded(driver, shell):
    driver("eval", HOLD)
    driver("fill", ITS_FIELD, "add the totals")
    # Both presses precede the delayed announcement, even on a busy machine.
    driver("eval", f"document.querySelector({SEND!r}).click(); document.querySelector('#av-fold').click()")
    wait_for(lambda: send_state(driver) == ("Sending…", "true"), "the delayed announcement")
    assert driver("get", "attr", "#av-fold", "aria-expanded")["value"] == "false"


def test_send_progress_preserves_a_newer_draft_refusal(page, driver, report_page):
    comment_on_row(page, MARCH, "a draft")
    driver("fill", ITS_FIELD, "add the totals")
    # Hold the chat response; refuse the second POST before the pending announcement.
    driver("eval", HOLD)
    driver("eval", """(() => {
      document.querySelector('#av-form button').click();
      const held = window.fetch;
      window.fetch = () => Promise.resolve(new Response('draft refused', {status: 400}));
      document.querySelector('.av-send-all').click();
      window.fetch = held;
    })()""")
    wait_for(lambda: send_state(driver) == ("Sending…", "true"), "the delayed announcement")
    assert driver("is", "visible", REFUSED)["visible"]
    assert "draft refused" in driver("get", "text", REFUSED)["text"]


def test_a_send_that_is_never_answered_ends_in_words_and_can_be_sent_again(driver, shell):
    subject = deliver.canonical(str(shell))
    driver("eval", f"{STALL}(600)")
    driver("fill", ITS_FIELD, "add the totals")
    driver("click", SEND)
    # No answer comes. Past the wait the send is over: an alert says what may have become of the message
    # and what to do, and the line that said it was being sent is gone.
    wait_for(lambda: driver("is", "visible", REFUSED)["visible"], "the line that says no answer came")
    assert driver("get", "text", REFUSED)["text"] == (
        "May not have been sent: the page server did not answer within 30 seconds. Your message is back in its box. "
        "Check the conversation before retrying: sending again can create a duplicate."
    )
    assert driver("get", "attr", REFUSED, "role")["value"] == "alert"
    readable(driver, REFUSED, "after a send that was never answered")
    assert driver("is", "visible", SAID)["visible"] is False
    assert driver("eval", "waits")["result"] == 30_000, "the wait this test cut short is the one the line names"

    # Send is itself again with the message back in its field, and the same press sends it.
    assert send_state(driver) == ("Send", None)
    assert driver("get", "value", ITS_FIELD)["value"] == "add the totals"
    driver("eval", "answer()")
    driver("click", SEND)
    wait_for(lambda: len(threads.Thread(subject).requests) == 1, "the message to be filed")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals"]
    wait_for(lambda: send_state(driver) == ("Send", None), "Send to be itself again")
    assert driver("is", "visible", REFUSED)["visible"] is False and driver("get", "value", ITS_FIELD)["value"] == ""


def test_a_refused_send_is_an_alert_in_words_that_can_be_read(driver, shell):
    subject = deliver.canonical(str(shell))
    # More text than a request holds, which the field's own limit never lets a user type.
    long = f"document.querySelector({ITS_FIELD!r}).value = 'add the totals '.repeat(700)"
    for view in each_view(driver):
        driver("eval", long)
        driver("click", ITS_FIELD)
        driver("press", "Enter")
        wait_for(lambda: driver("is", "visible", REFUSED)["visible"], "the line that says the send was refused")
        said = driver("get", "text", REFUSED)["text"]
        # What was refused and what became of the message, in words; the red border is not the only sign.
        assert said == "Not sent: a request's text holds at most 10000 characters. Your message is back in its box.", view
        assert driver("get", "attr", REFUSED, "role")["value"] == "alert", view
        readable(driver, REFUSED, view)
        # The quiet line is for progress and for what went right; hidden now, it is painted the same when shown.
        assert driver("get", "attr", SAID, "role")["value"] == "status", view
        readable(driver, SAID, view)
        # The refusal ends the send: Send is itself again, and the message is back to be cut and sent.
        assert send_state(driver) == ("Send", None), view
        assert driver("get", "value", ITS_FIELD)["value"].startswith("add the totals add the totals"), view
    assert threads.Thread(subject).requests == {}
