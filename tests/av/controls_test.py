"""The shell's shared controls in a real Chrome: Send, its field and the two lines that say what came of
a send, which are the first controls built on .av-button, .av-field and .av-status (pages.py).

This file is the example for a page with controls of its own. Open that page, then check each control
with the helpers of controls_support.py, which take a selector: `follows` for the tokens it reads from
the root, `shows_keyboard_focus` and `readable`, in each view `each_view` gives."""

import json
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest
from avlib import deliver, threads
from avlib.board import paths
from browser_support import AGENT_BROWSER, comment_mode, comment_on_row, html_page, line, wait_for
from controls_support import (
    BUTTON,
    FIELD,
    FOCUS,
    PRIMARY,
    REFUSAL,
    STATUS,
    VIEWS,
    each_view,
    follows,
    readable,
    shows_keyboard_focus,
)
from opened import open_page
from server_support import own_host

# The riddle page's fixtures (its built client, a riddle note in the browser) live with its tests.
sys.path.insert(0, str(Path(__file__).parent / "riddle"))
pytest_plugins = ("riddle_browser_support",)
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]
MARCH, APRIL = 1, 2


@pytest.fixture()
def report_page(show, page, tmp_path):
    """An HTML report with known selections for comment-mode tests."""
    site = tmp_path / "site"
    site.mkdir()
    report = site / "report.html"
    report.write_text(html_page(line(0, "Sales by month"), line(MARCH, "March"), line(APRIL, "April")))
    page("open", show(report))
    comment_mode(page)
    return report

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
def shell(show, page, tmp_path):
    """An HTML page open in its shell: the file it was opened from."""
    # Its own directory: the watcher follows everything beside the page, and tmp_path holds the server's state.
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text("<p>Sales by month</p>")
    page("open", show(site / "report.html"))
    return site / "report.html"


def send_state(page):
    """What Send says, and whether it says its action is under way."""
    return page("get", "text", SEND)["text"], page("get", "attr", SEND, "aria-busy")["value"]


def test_send_and_its_field_take_their_look_from_the_roots_tokens(page, shell):
    for view in each_view(page):
        follows(page, SEND, PRIMARY, view)
        follows(page, ITS_FIELD, FIELD, view)
        follows(page, REFUSED, REFUSAL, view)
        follows(page, SAID, STATUS, view)


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_edit_toggle_and_the_boxs_save_take_their_look_from_the_roots_tokens(page, show, tmp_path):
    # The editor's controls are the shared button too: the Edit toggle in the panel's head, and the
    # box's Save. A doc page holds the client that draws them.
    # red-first: exempt — .av-button already follows the tokens on base; these lines widen the roster.
    doc = tmp_path / "plan.md"
    doc.write_text("---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step.\n")
    page("open", show(doc))
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to stand in the panel's head")
    # The box open on the doc's paragraph, as the client keeps it: a reload draws it back, with Save.
    signed = urllib.parse.urlsplit(page("get", "url")["url"]).path.split("/")[2]
    block = {"lines": "6-6", "was": "Ship the `alpha` step.", "draft": "Ship the `alpha` step.",
             "phase": "open", "from": None, "said": None, "disk": None}
    kept = json.dumps({"mode": {"name": "edit"}, "block": block})
    page("eval", f"(() => {{ sessionStorage.setItem({json.dumps('av-edit:' + signed)}, {json.dumps(kept)}); return true }})()")
    page("reload")
    # `is visible` on a box that is not in the page yet raises instead of answering False:
    # wait for the box first, as doc_edit_ui does.
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 1, "the box to return after the reload")
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to show")
    wait_for(lambda: page("is", "visible", "#av-edit-save")["visible"], "the box's Save to show")
    for view in each_view(page):
        follows(page, "#av-edit", PRIMARY, view)
        follows(page, "#av-edit-save", PRIMARY, view)



@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_aria_disabled_looks_disabled(page, show, tmp_path):
    """A control that cannot be used but must keep the keyboard's focus carries `aria-disabled`, and
    the shared class gives it the look `:disabled` has: the Edit toggle is such a button."""
    doc = tmp_path / "plan.md"
    doc.write_text("---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step.\n")
    page("open", show(doc))
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to stand in the panel's head")
    # The look is the shared class's: the module that draws the toggle holds no rule for it.
    own = page("eval", """(() => {
      const found = [...document.querySelectorAll("style")].find((s) => s.textContent.includes("#av-edit-status"))
      return found === undefined ? "" : found.textContent
    })()""")["result"]
    assert "[aria-disabled" not in own, "the toggle's own style names aria-disabled"
    # Two shared buttons under Send's form: one :disabled, one aria-disabled, and the computed look is the same.
    page("eval", """(() => {
      const form = document.querySelector("#av-form")
      const dead = Object.assign(document.createElement("button"), { id: "av-test-dead", className: "av-button", textContent: "Dead", type: "button" })
      dead.disabled = true
      const held = Object.assign(document.createElement("button"), { id: "av-test-held", className: "av-button", textContent: "Held", type: "button" })
      held.setAttribute("aria-disabled", "true")
      form.append(dead, held)
    })()""")
    looks = """(() => {
      const at = (id) => { const s = getComputedStyle(document.querySelector(id)); return [s.opacity, s.cursor] }
      return [at("#av-test-dead"), at("#av-test-held")]
    })()"""
    for view in each_view(page):
        disabled, held = page("eval", looks)["result"]
        assert held == disabled, f"{view}: aria-disabled computes {held}, :disabled {disabled}"



def test_send_shows_where_the_keyboard_is(page, shell):
    for view in each_view(page):
        # By the keyboard, as a ring is drawn for: from the field, Tab leads to Send.
        page("click", ITS_FIELD)
        shows_keyboard_focus(page, ITS_FIELD, view)
        page("press", "Tab")
        shows_keyboard_focus(page, SEND, view)
        follows(page, SEND, FOCUS, view)
        readable(page, SEND, view)



def test_a_send_under_way_says_so_and_takes_no_second_press(page, shell):
    subject = deliver.canonical(str(shell))
    assert send_state(page) == ("Send", None)
    page("eval", HOLD)
    page("fill", ITS_FIELD, "add the totals")
    page("click", SEND)
    wait_for(lambda: page("eval", "heldPosts()")["result"] == 1, "the message to be posted")
    # Pending: in the state its style and a screen reader read, and, a moment into the wait, in words.
    # It keeps the focus the click gave it.
    wait_for(lambda: send_state(page) == ("Sending…", "true"), "Send to say the message is being sent")
    assert page("eval", f"document.activeElement === document.querySelector({SEND!r})")["result"]
    readable(page, SEND, "while pending")

    # What is typed meanwhile waits in the box: neither a press nor Enter sends it while the first is out.
    page("fill", ITS_FIELD, "and the averages")
    page("click", SEND)
    page("press", "Enter")  # Send has the focus: Enter presses it
    page("click", ITS_FIELD)
    page("press", "Enter")
    assert page("eval", "heldPosts()")["result"] == 1, "no second post while the first is out"
    assert page("get", "value", ITS_FIELD)["value"] == "and the averages"
    assert send_state(page) == ("Sending…", "true")

    # Answered, Send is itself again, one message was filed, and the same press sends the next.
    page("eval", "release()")
    wait_for(lambda: send_state(page) == ("Send", None), "Send to be itself again")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals"]
    page("click", SEND)
    wait_for(lambda: len(threads.Thread(subject).requests) == 2, "the message that waited to be filed")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals", "and the averages"]
    wait_for(lambda: send_state(page) == ("Send", None), "Send to be itself again")
    assert page("get", "value", ITS_FIELD)["value"] == ""



def test_a_send_under_way_is_said_in_the_status_line(page, shell):
    page("eval", HOLD)
    page("fill", ITS_FIELD, "add the totals")
    page("click", SEND)
    # A screen reader reads out a status line's new words, and not a button's new name: the line says what
    # Send says, where it can be read, and nothing is alerted.
    wait_for(lambda: page("is", "visible", SAID)["visible"], "the status line to say the message is being sent")
    assert page("get", "text", SAID)["text"] == page("get", "text", SEND)["text"] == "Sending…"
    assert page("get", "attr", SAID, "role")["value"] == "status"
    assert page("is", "visible", REFUSED)["visible"] is False
    readable(page, SAID, "while a send is under way")

    # Answered, the line goes: nothing says a send is under way once it is over.
    page("eval", "release()")
    wait_for(lambda: send_state(page) == ("Send", None), "Send to be itself again")
    assert page("is", "visible", SAID)["visible"] is False



def test_send_progress_keeps_the_panel_folded(page, shell):
    page("eval", HOLD)
    page("fill", ITS_FIELD, "add the totals")
    # Both presses precede the delayed announcement, even on a busy machine.
    page("eval", f"document.querySelector({SEND!r}).click(); document.querySelector('#av-fold').click()")
    wait_for(lambda: send_state(page) == ("Sending…", "true"), "the delayed announcement")
    assert page("get", "attr", "#av-fold", "aria-expanded")["value"] == "false"



def test_send_progress_preserves_a_newer_draft_refusal(page, report_page):
    comment_on_row(page, MARCH, "a draft")
    page("fill", ITS_FIELD, "add the totals")
    # Hold the chat response; refuse the second POST before the pending announcement.
    page("eval", HOLD)
    page("eval", """(() => {
      document.querySelector('#av-form button').click();
      const held = window.fetch;
      window.fetch = () => Promise.resolve(new Response('draft refused', {status: 400}));
      document.querySelector('.av-send-all').click();
      window.fetch = held;
    })()""")
    wait_for(lambda: send_state(page) == ("Sending…", "true"), "the delayed announcement")
    assert page("is", "visible", REFUSED)["visible"]
    assert "draft refused" in page("get", "text", REFUSED)["text"]



def test_a_send_that_is_never_answered_ends_in_words_and_can_be_sent_again(page, shell):
    subject = deliver.canonical(str(shell))
    page("eval", f"{STALL}(600)")
    page("fill", ITS_FIELD, "add the totals")
    page("click", SEND)
    # No answer comes. Past the wait the send is over: an alert says what may have become of the message
    # and what to do, and the line that said it was being sent is gone.
    wait_for(lambda: page("is", "visible", REFUSED)["visible"], "the line that says no answer came")
    assert page("get", "text", REFUSED)["text"] == (
        "May not have been sent: the page server did not answer within 30 seconds. Your message is back in its box. "
        "Check the conversation before retrying: sending again can create a duplicate."
    )
    assert page("get", "attr", REFUSED, "role")["value"] == "alert"
    readable(page, REFUSED, "after a send that was never answered")
    assert page("is", "visible", SAID)["visible"] is False
    assert page("eval", "waits")["result"] == 30_000, "the wait this test cut short is the one the line names"

    # Send is itself again with the message back in its field, and the same press sends it.
    assert send_state(page) == ("Send", None)
    assert page("get", "value", ITS_FIELD)["value"] == "add the totals"
    page("eval", "answer()")
    page("click", SEND)
    wait_for(lambda: len(threads.Thread(subject).requests) == 1, "the message to be filed")
    assert [request.text for request in threads.Thread(subject).requests.values()] == ["add the totals"]
    wait_for(lambda: send_state(page) == ("Send", None), "Send to be itself again")
    assert page("is", "visible", REFUSED)["visible"] is False and page("get", "value", ITS_FIELD)["value"] == ""



def test_a_refused_send_is_an_alert_in_words_that_can_be_read(page, shell):
    subject = deliver.canonical(str(shell))
    # More text than a request holds, which the field's own limit never lets a user type.
    long = f"document.querySelector({ITS_FIELD!r}).value = 'add the totals '.repeat(700)"
    for view in each_view(page):
        page("eval", long)
        page("click", ITS_FIELD)
        page("press", "Enter")
        wait_for(lambda: page("is", "visible", REFUSED)["visible"], "the line that says the send was refused")
        said = page("get", "text", REFUSED)["text"]
        # What was refused and what became of the message, in words; the red border is not the only sign.
        assert said == "Not sent: a request's text holds at most 10000 characters. Your message is back in its box.", view
        assert page("get", "attr", REFUSED, "role")["value"] == "alert", view
        readable(page, REFUSED, view)
        # The quiet line is for progress and for what went right; hidden now, it is painted the same when shown.
        assert page("get", "attr", SAID, "role")["value"] == "status", view
        readable(page, SAID, view)
        # The refusal ends the send: Send is itself again, and the message is back to be cut and sent.
        assert send_state(page) == ("Send", None), view
        assert page("get", "value", ITS_FIELD)["value"].startswith("add the totals add the totals"), view
    assert threads.Thread(subject).requests == {}



# Which of the page's stylesheets give one of `names` a value, and what the element the board is drawn in
# computes for each. A linked stylesheet is the board's; the shell's own is inline.
SCALE_ON_THE_BOARD = """((names) => {
  const declares = (rules) => [...rules].some((rule) =>
    (rule.style && names.some((name) => rule.style.getPropertyValue(name))) || (rule.cssRules && declares(rule.cssRules)))
  const computed = getComputedStyle(document.querySelector("#board-root"))
  return {
    declaredBy: [...document.styleSheets].filter((sheet) => declares(sheet.cssRules))
      .map((sheet) => sheet.href ? "the board's" : "the shell's"),
    computed: Object.fromEntries(names.map((name) => [name, computed.getPropertyValue(name).trim()])),
  }
})"""


@pytest.fixture()
def board_page(servers, page, tmp_path, monkeypatch):
    """The one board's page open in the browser, with the board's stylesheets linked as a build links them:
    the dist is written here, and its one stylesheet is every stylesheet of av/web/src. Its script is empty:
    the styles are what a test reads, and they need no client and no build."""
    dist = tmp_path / "dist"
    (dist / ".vite").mkdir(parents=True)
    (dist / ".vite" / "manifest.json").write_text(json.dumps({"src/main.jsx": {"file": "main.js", "css": ["main.css"]}}))
    (dist / "main.js").write_text("")
    root = Path(__file__).resolve().parents[2]
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", ":(glob)av/web/src/**/*.css"],
                            capture_output=True, text=True, timeout=30, check=True).stdout
    sheets = [root / name for name in listed.split("\0") if name]
    (dist / "main.css").write_text("\n".join(sheet.read_text() for sheet in sheets))
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    hub = paths.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html><body><p>The one board.</p></body></html>")
    signed = open_page(hub)
    page("open", f"http://{own_host(signed)}/p/{signed}/")


def test_the_board_page_inherits_the_scale(page, board_page):
    names = ["--space-2", "--radius-2", "--type-body"]
    wait_for(
        lambda: page("eval", "[...document.styleSheets].some((sheet) => sheet.href)")["result"],
        "the board's stylesheet to load",
    )
    seen = page("eval", f"{SCALE_ON_THE_BOARD}({json.dumps(names)})")["result"]
    # The shell's stylesheet alone gives them a value: the board's, loaded beside it, reads them and sets none.
    assert seen["declaredBy"] == ["the shell's"]
    # So where the board is drawn they compute to the shell's own values, written out here.
    assert seen["computed"] == {"--space-2": "0.5rem", "--radius-2": "0.5rem", "--type-body": "0.875rem"}



RIDDLE_SEND = "#rd-bar .rd-bar-send"
RIDDLE_ITEM = "[role=menu] .rd-export-item"  # the first item of the open Export menu, the riddle page's popup


def test_the_riddle_pages_send_and_export_menu_take_their_look_from_the_roots_tokens(riddle):
    riddle.open()
    riddle.wait('!!document.querySelector("#rd-setup button")', "the setup bar to be drawn")
    for theme, width in VIEWS:
        riddle.page("set", "media", theme)
        riddle.page("set", "viewport", str(width), "800")
        view = f"in {theme} at {width}px"
        follows(riddle.page, RIDDLE_SEND, PRIMARY, view)
        riddle.page("find", "role", "button", "click", "--name", "Export", "--exact")
        riddle.wait(f"!!document.querySelector({json.dumps(RIDDLE_ITEM)})", "the Export menu to open")
        follows(riddle.page, RIDDLE_ITEM, BUTTON, view)
        riddle.page("press", "Escape")
        riddle.wait(f"!document.querySelector({json.dumps(RIDDLE_ITEM)})", "the Export menu to close")

