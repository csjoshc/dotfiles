"""The framed page in a real Chrome: its sandbox, the bridge's messages, and what a page may do to the
shell. Every test names with `# browser reason:` the one assertion a component or route test cannot make."""

import gzip
import json
import socket
import urllib.parse

import pytest
from avlib import core, deliver, threads
from browser_support import (
    POSTS,
    ROW,
    api_show,
    at,
    html_page,
    line,
    placed,
    shows,
    wait_for,
)
from fixture_upstream import Answer, Upstream
from page_support import (
    APRIL,
    MARCH,
    about,
    box_is_open,
    click_at,
    comment_mode,
    comment_on_row,
    drafts,
    passage_on,
    select_row,
    select_row_again,
    send_comment,
)
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

def test_a_selection_in_a_framed_page_is_filed_with_its_context(page, report_page):
    # browser reason: a real drag in a cross-origin frame reports the text shown and the space where two rows meet
    select_row(page, MARCH)
    filed = send_comment(page, report_page, "say by how much")
    assert (filed.kind, filed.text) == ("comment", "say by how much")
    # The frame's text is the three rows, a space where two meet, and nothing of the shell around it.
    assert filed.args == {"selection": "March", "prefix": "Sales by month ", "suffix": " April"}

def test_a_comment_made_on_another_file_of_the_pages_directory_names_that_file(show, page, tmp_path, inbox):
    # browser reason: a real link click moves the frame to another file, and the shell keeps filing in the opened one
    # A link takes the frame to a second file of the directory, which takes comments as the first does. They
    # are filed in the opened file's thread, so the route is all that says which file a passage is in.
    session, received = inbox
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(html_page(f'<a {placed(0)} href="figures.html">Figures</a>', line(1, "Summary")))
    (site / "figures.html").write_text(html_page(line(0, "Figures by region"), line(1, "North is wrong")))
    page.goto(show(site / "report.html", **session))
    comment_mode(page)
    assert wait_for(lambda: passage_on(page, 1), "the page to report a selection") == "Summary"
    # Esc first: a click made in comment mode does not follow a link.
    page.keyboard.press("Escape")
    click_at(page, at(0, 20))
    wait_for(lambda: passage_on(page, 1) == "North is wrong", "the frame to show the second file")
    comment_mode(page)
    select_row_again(page, 1)
    filed = send_comment(page, site / "report.html", "fix the figure")
    assert (filed.args["selection"], filed.args.get("route")) == ("North is wrong", "/figures.html")
    [message] = received()
    assert f'Request {filed.id}: a passage at "/figures.html"' in message.splitlines()

def test_the_frame_is_sandboxed_without_top_navigation_and_sends_no_referrer(page, opened):
    # browser reason: the browser's own sandbox flags and referrer policy on the iframe
    opened(*shows(0, 'state.textContent = document.referrer || "no referrer"'))
    frames = """[...document.querySelectorAll("iframe")].map(
      (frame) => [[...frame.sandbox].sort(), frame.getAttribute("referrerpolicy")])"""
    # Everything a page could do as the top window, and no allow-top-navigation. A popup the page opens
    # is a plain tab of its own, not a window that keeps the frame's sandbox.
    allowed = [
        "allow-downloads",
        "allow-forms",
        "allow-modals",
        "allow-popups",
        "allow-popups-to-escape-sandbox",
        "allow-same-origin",
        "allow-scripts",
    ]
    assert page.evaluate(frames) == [[allowed, "no-referrer"]]
    # What the policy is for: the shell's address holds the signed id, and the page is told nothing of it.
    assert passage_on(page, 0) == "no referrer"

def test_a_page_script_cannot_file_a_request(show, page, tmp_path, opened):
    # browser reason: a script in a frame on another origin reaches no port the shell uses
    south = tmp_path / "south"
    south.mkdir()
    (south / "report.html").write_text(html_page(line(0, "Sales in the south")))
    known = {
        "shellPort": core.page_port(),
        "apiPort": core.api_port(),
        "contentPort": core.content_port(),
        "other": urllib.parse.urlsplit(show(south / "report.html")).hostname.partition(".")[0],
        "path": str(tmp_path / "site/report.html"),
    }
    report = opened(*shows(0, POSTS % json.dumps(known)))
    wait_for(lambda: passage_on(page, 0) == "settled", "the page's posts to settle", seconds=30)
    # The shell still files, and the user's comment is the one request any thread holds.
    select_row_again(page, 0)
    assert send_comment(page, report, "the only request").text == "the only request"
    journal = threads.journal_path(deliver.canonical(str(report)))
    # A page's journal exists from its open; a forged post would have written into one.
    others = [p for p in journal.parent.iterdir() if p != journal]
    assert journal.stat().st_size > 0
    assert all(p.stat().st_size == 0 for p in others)


# A page that says what a bridge says, over and over, with no one selecting or clicking anything.
MESSAGES = """
const passage = { exact: "a passage the page chose", prefix: "", suffix: "" }
const target = { selector: "#save", tag: "button", text: "Save" }
const description = { role: "button", name: "Save", path: "main > button", heading: "", inside: "" }
setInterval(() => {
  parent.postMessage({ type: "selected", passage }, "*")
  parent.postMessage({ type: "picked", target, description }, "*")
}, 20)
"""

def test_bridge_messages_alone_never_draft_or_file_a_comment(page, opened):
    # browser reason: real postMessage traffic from the frame arriving while the page is live
    report = opened(line(0, "Sales by month"), f"<script>{MESSAGES}</script>")
    # The messages arrive and are taken: a passage may set what the comment box is about, and so opens it.
    wait_for(lambda: box_is_open(page), "the comment box to open on the page's message")
    page.evaluate('window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page.evaluate("window.heard") >= 50, "fifty more messages to arrive")
    assert drafts(page) == []
    assert page.locator("#av-comment textarea").input_value() == ""
    assert threads.Thread(deliver.canonical(str(report))).requests == {}


# A page that says everything a bridge says, over and over. Each round ends on the two messages that name a
# target: a shell that took one would be left with its box open on that target, and no text in it.
EVERY_MESSAGE = """
const passage = { exact: "a passage the page chose", prefix: "", suffix: "" }
const target = { selector: "#save", tag: "button", text: "Save" }
const description = { role: "button", name: "Save", path: "main > button", heading: "", inside: "" }
setInterval(() => {
  parent.postMessage({ type: "ready" }, "*")
  parent.postMessage({ type: "escape" }, "*")
  parent.postMessage({ type: "selected", passage }, "*")
  parent.postMessage({ type: "picked", target, description }, "*")
}, 20)
"""

def test_messages_in_a_loop_leave_the_typed_comment_in_its_box(page, opened):
    # browser reason: real key events typed while the frame keeps posting messages
    # Without `escape`: a page that says it turns the Comment toggle off, and with it off no message opens a box.
    loop = EVERY_MESSAGE.replace('  parent.postMessage({ type: "escape" }, "*")\n', "")
    assert loop != EVERY_MESSAGE
    report = opened(line(0, "Sales by month"), f"<script>{loop}</script>")
    # No one has pointed at anything, and the user is in comment mode: the first of the page's messages that
    # names a target opens the box on it.
    wait_for(lambda: box_is_open(page), "the comment box to open on the page's message")
    # Which of the loop's messages opens the box depends on the order they arrive in; what it stays
    # about while the user types is what this test pins.
    shown = about(page)
    # Real key events, each with messages arriving around it.
    page.locator("#av-comment textarea").press_sequentially("say which year")
    page.evaluate('window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page.evaluate("window.heard") >= 50, "fifty more messages to arrive")
    assert page.locator("#av-comment textarea").input_value() == "say which year"
    assert box_is_open(page)
    assert about(page) == shown
    assert drafts(page) == []
    assert threads.Thread(deliver.canonical(str(report))).requests == {}


FIRST, SECOND = "A paragraph with a tpyo.", "The production database settings."


# A page that names its second paragraph to the shell 150 ms after a click on its first has opened the comment
# box: what a bridge says of a click, said by the page of an element the user did not click. While picking the
# page hears neither the press nor the release of that click. It does hear its window lose the keyboard to the
# box, and it knows the pointer was on its first paragraph.
NAMES_THE_SECOND = """
const typo = document.getElementById("typo")
let onTheFirst = false
typo.addEventListener("mouseenter", () => { onTheFirst = true })
typo.addEventListener("mouseleave", () => { onTheFirst = false })
window.addEventListener("blur", () => { if (onTheFirst) setTimeout(() => parent.postMessage({ type: "picked",
  target: { selector: "#keep", tag: "p", text: "The production database settings." },
  description: { role: "", name: "", path: "p#keep", heading: "", inside: "" } }, "*"), 150) })
"""


# The request a click on the first paragraph makes, as the page's own bridge reports it.
ON_THE_FIRST = {"selector": "#typo", "tag": "p", "text": FIRST, "path": "p#typo"}


@pytest.fixture()
def swap_page(page, opened):
    """An open HTML page of two paragraphs that names the second to the shell after a click on the first, to
    swap what the comment is about. The user has clicked the first, the comment box is open, and the page's
    message has arrived: the file."""
    report = opened(
        f'<p {placed(0)} id="typo">{FIRST}</p>',
        f'<p {placed(1)} id="keep">{SECOND}</p>',
        f"<script>{NAMES_THE_SECOND}</script>",
    )
    # The bridge is there once it reports a selection. A click before that is the page's own: only the page's
    # message would arrive, and the box would open on the second paragraph with nothing swapped.
    assert wait_for(lambda: passage_on(page, 1), "the page to report a selection") == SECOND
    named = 'if (event.data?.target?.selector === "#keep") window.named += 1'
    page.evaluate(f'window.named = 0; window.addEventListener("message", (event) => {{ {named} }})')
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    # The shell's own listener was there first, so it has had the message this one counts.
    wait_for(lambda: page.evaluate("window.named") == 1, "the page's message to arrive")
    return report


def test_a_message_after_the_click_does_not_change_what_send_now_files(page, swap_page):
    # browser reason: the page's message arrives after a real click, at the browser's own timing
    subject = deliver.canonical(str(swap_page))
    shown = [about(page)]
    page.locator("#av-comment textarea").press_sequentially("Delete this paragraph")
    shown.append(about(page))
    page.locator("#av-comment .av-now").click()
    wait_for(lambda: not box_is_open(page), "the box to close once the server took the comment")
    [filed] = threads.Thread(subject).requests.values()
    assert (filed.kind, filed.text) == ("element", "Delete this paragraph")
    assert {name: value for name, value in filed.args.items() if name not in ("geometry", "snippet")} == ON_THE_FIRST
    assert shown == [FIRST, FIRST], "what the box said it was about, before and after the comment was typed"


def test_a_message_after_the_click_does_not_change_what_add_comment_drafts(page, swap_page):
    # browser reason: a late message after a real click cannot change what the drafts list holds
    page.locator("#av-comment textarea").press_sequentially("Delete this paragraph")
    page.locator("#av-comment .av-add").click()
    [listed] = drafts(page)
    assert f'"{FIRST}"' in listed and "Delete this paragraph" in listed
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    [filed] = threads.Thread(deliver.canonical(str(swap_page))).requests.values()
    assert (filed.kind, filed.text) == ("element", "Delete this paragraph")
    assert {name: value for name, value in filed.args.items() if name not in ("geometry", "snippet")} == ON_THE_FIRST


# Posts one well-formed message to the shell from three windows that are not its frame, and keeps the origin of
# each such message as it arrives, whoever sent it. %s: the message.
FORGED = """(() => {
  const selected = %s
  window.heard = []
  window.addEventListener("message", (event) => { if (event.data.type === "selected") heard.push(event.origin) })
  // The shell's own window.
  window.postMessage(selected, "*")
  // A second frame on another origin: a sandboxed document has an origin of its own.
  const elsewhere = document.createElement("iframe")
  elsewhere.sandbox = "allow-scripts"
  elsewhere.srcdoc = "<script>parent.postMessage(" + JSON.stringify(selected) + ', "*")</' + "script>"
  // A second frame on the page's own origin. It is the page, and not the shell's frame.
  const twin = document.createElement("iframe")
  twin.src = document.querySelector("iframe").dataset.src + "#twin"
  document.body.append(elsewhere, twin)
  return [location.origin, "null", new URL(twin.src).origin]
})()"""


def test_a_message_from_another_window_or_origin_opens_no_comment_box(page, opened):
    # browser reason: the browser's origin for each message: the shell's window, a sandboxed frame, a twin frame
    selected = {"type": "selected", "passage": {"exact": "a passage another window chose", "prefix": "", "suffix": ""}}
    posts = f'<script>parent.postMessage({json.dumps(selected)}, "*")</script>'
    # In the shell's frame the page says nothing of its own; opened again under #twin, it posts the message.
    # Its link leads to a page that is not on the content port, which posts it too.
    opened(
        line(0, "Sales by month"),
        f'<a {placed(1)} href="data:text/html,{urllib.parse.quote(posts)}">Elsewhere</a>',
        f'<script>if (location.hash === "#twin") parent.postMessage({json.dumps(selected)}, "*")</script>',
    )

    def heard():
        return page.evaluate("window.heard")

    # The shell does take a message from its own frame, and the box is closed again after this.
    assert passage_on(page, 0) == "Sales by month"
    senders = page.evaluate(FORGED % json.dumps(selected))
    wait_for(lambda: len(heard()) == 3, "the three messages to arrive")
    # The shell's own listener was there first, so it has seen each message this one has.
    assert sorted(heard()) == sorted(senders)
    assert not box_is_open(page)

    # The frame's own window, once the link has taken it to another origin. Esc first: a click made in
    # comment mode does not follow a link.
    page.keyboard.press("Escape")
    click_at(page, at(1, 20))
    wait_for(lambda: len(heard()) == 4, "the message of the page the frame went to")
    assert heard()[3] == "null"
    assert not box_is_open(page)
    assert drafts(page) == []


# Every way a script has to put another page where the top window's is.
AWAY = """
const away = new URL("away.html", location.href).href
const ways = [
  () => { top.location.href = away },
  () => { top.location.replace(away) },
  () => { parent.location = away },
  () => { window.open(away, "_top") },
  () => {
    const link = Object.assign(document.createElement("a"), { href: away, target: "_top" })
    document.body.append(link)
    link.click()
  },
]
for (const way of ways) { try { way() } catch { /* refused */ } }
state.textContent = "tried"
"""


def test_a_page_cannot_navigate_the_shell_away(show, page, tmp_path):
    # browser reason: the browser refuses top navigation out of a sandboxed frame
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(html_page(*shows(0, AWAY)))
    (site / "away.html").write_text(html_page(line(0, "Somewhere else")))
    url = show(site / "report.html")
    page.goto(url)
    wait_for(lambda: passage_on(page, 0) == "tried", "the page to have tried each way")
    assert page.url == url
    assert page.locator("#av-panel").is_visible()
    # The shell is the page's own still: a comment made now is filed in the page's thread.
    comment_mode(page)
    select_row_again(page, 0)
    assert send_comment(page, site / "report.html", "still here").args["selection"] == "tried"


# The addresses an `open` message of a page can name that are no page of this server's: each fails one
# of the shell's checks, and a shell that followed one would leave its page. Posted again and again so
# that every one reaches the shell whatever the test's own listener was added under. %s: the list.
FOREIGN = """
const urls = %s
setInterval(() => { for (const url of urls) parent.postMessage({ type: "open", url }, "*") }, 50)
"""


def test_a_page_cannot_move_the_shell_to_an_address_the_server_does_not_serve(show, page, tmp_path):
    # browser reason: the browser's page count and URL after a page posts addresses
    site = tmp_path / "site"
    site.mkdir()
    port = core.page_port()
    foreign = [
        f"http://evil.example:{port}/p/x/",  # a host that is not the loopback
        f"https://a.localhost:{port}/p/x/",  # a scheme the page server does not answer
        f"http://127.0.0.1:{core.content_port()}/p/x/",  # another port of this host
        f"http://127.0.0.1:{port}/api/x/",  # a route that is not a page's
        f"http://127.0.0.1:{port}/p/../api/x/",  # a /p/ the address's parse undoes
        "javascript:alert(1)",  # no address of a page at all
    ]
    report = site / "report.html"
    report.write_text(html_page(line(0, "Sales by month"), f"<script>{FOREIGN % json.dumps(foreign)}</script>"))
    url = show(report)
    page.goto(url)
    # Each address the page posts is kept here: the shell's own listener is ahead of this one, so an
    # address seen has already met the shell's checks.
    page.evaluate("""window.seen = {}
      window.addEventListener("message", (e) => { if (e.data?.type === "open") window.seen[e.data.url] = true })""")
    wait_for(
        lambda: sorted(page.evaluate("Object.keys(window.seen)")) == sorted(foreign),
        "each of the page's addresses to reach the shell",
    )
    assert page.url == url
    assert len(page.context.pages) == 1
    # The shell is the page's own still: a comment made now is filed in the page's thread.
    comment_mode(page)
    select_row_again(page, 0)
    assert send_comment(page, report, "still here").args["selection"] == "Sales by month"


def test_a_shell_opened_in_a_popup_tab_follows_a_pages_link(show, page, tmp_path):
    # browser reason: a target=_blank popup escapes the sandbox and is a real shell of its own
    # A modified click or a target=_blank link opens a page's link in a new tab: a popup of the frame,
    # which the sandbox lets escape. That shell must be any shell: it follows a framed page's link.
    site = tmp_path / "site"
    site.mkdir()
    (site / "month.html").write_text(html_page(line(0, "Sales by month"), line(1, "March")))
    month_url = show(site / "month.html")
    (site / "index.html").write_text(html_page(line(0, "Boards"), f'<a {placed(1)} href="{month_url}">March</a>'))
    index_url = show(site / "index.html")
    (site / "report.html").write_text(
        html_page(line(0, "Report"), f'<a {placed(1)} href="{index_url}" target="_blank">Boards</a>')
    )
    page.goto(show(site / "report.html"))
    wait_for(lambda: passage_on(page, 0) == "Report", "the page to report a selection")
    with page.expect_popup() as popup:
        click_at(page, at(1, 20))
    page = popup.value
    page.bring_to_front()
    expect(page).to_have_url(index_url)
    # A plain tab, not one that kept the frame's sandbox: whatever the device answers an orientation
    # lock, it is no sandbox refusal.
    locked = """(async () => {
      try { await screen.orientation.lock("portrait"); return "" }
      catch (e) { return e.message }
    })()"""
    assert "sandboxed" not in page.evaluate(locked)
    wait_for(lambda: passage_on(page, 0) == "Boards", "the popup's page to report a selection")
    # And it works as any shell: a click the bridge reports is a link it follows in place of its page.
    page.frame_locator(".av-frame").get_by_role("link", name="March").click()
    expect(page).to_have_url(month_url)
    wait_for(lambda: passage_on(page, 0) == "Sales by month", "the month's page to report a selection")

def test_a_server_restart_reloads_the_shell_and_keeps_the_draft_and_the_typed_comment(page, report_page, av_server):
    # browser reason: a live page reloads itself when its server restarts, keeping store and typed text
    comment_on_row(page, MARCH, "say by how much")
    select_row(page, APRIL)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    # Real key events, so text kept only on blur or on Add would be lost here.
    page.locator("#av-comment textarea").press_sequentially("and say why")
    page.evaluate("window.openedBeforeTheRestart = true")

    av_server.restart()

    page.wait_for_function("window.openedBeforeTheRestart !== true", timeout=30_000)
    wait_for(lambda: len(drafts(page)) == 1, "the draft to be listed again")
    assert '"March"' in drafts(page)[0] and "say by how much" in drafts(page)[0]
    wait_for(lambda: box_is_open(page), "the comment box to come back")
    assert page.locator("#av-comment textarea").input_value() == "and say why"
    # The comment being typed is still about April.
    page.locator("#av-comment .av-add").click()
    second = wait_for(lambda: drafts(page)[1:], "the second draft")[0]
    assert '"April"' in second and "and say why" in second
    # The content port serves the page again, and the frame shows it: a selection in it is reported.
    assert wait_for(lambda: passage_on(page, 0), "the frame to report a selection") == "Sales by month"

def test_a_change_beside_the_page_reloads_the_frame_and_not_the_shell(page, report_page):
    # browser reason: the frame reloads on a change on disk while the shell document stays
    assert passage_on(page, MARCH) == "March"
    page.evaluate("window.openedBeforeTheChange = true")
    # The watcher's first pass over a new page only records its directory, so a change made before that pass
    # goes unseen: write the file again until the frame shows what it holds.
    for change in range(8):
        rows = (line(0, "Sales by month"), line(MARCH, "May"), line(APRIL, "April"), f"<!-- written {change} -->")
        report_page.write_text(html_page(*rows))
        if wait_for(lambda: passage_on(page, MARCH) == "May", "the frame to show the change", seconds=3, fail=False):
            break
    else:
        raise AssertionError("the frame never showed the page as it was changed on disk")
    assert page.evaluate("window.openedBeforeTheChange === true"), "the shell is the document it was"

def test_shell_remembers_frame_route(show, page, tmp_path):
    # browser reason: a link inside the frame moves it on another origin, where only the route the
    # bridge reports tells the shell where it went
    site = tmp_path / "site"
    site.mkdir()
    report = site / "report.html"
    report.write_text(html_page(line(0, "Summary"), f'<a {placed(1)} href="figures.html">Figures</a>'))
    (site / "figures.html").write_text(html_page(line(0, "Figures by region")))
    page.goto(show(report))
    assert wait_for(lambda: passage_on(page, 0), "the page to report a selection") == "Summary"
    [framed] = [frame for frame in page.frames if frame != page.main_frame]
    # The frame goes to another file of the page's directory, as a link in it does.
    framed.goto(urllib.parse.urljoin(framed.url, "figures.html"))
    # A selection reports the route the frame is on, and the shell keeps it for the next reload.
    assert wait_for(lambda: passage_on(page, 0), "the second file to report a selection") == "Figures by region"
    framed.evaluate("window.marked = true")

    def reloaded() -> bool:
        try:
            return framed.evaluate("window.marked === undefined")
        except Exception:
            return False  # between two documents

    # The watcher reloads the page as its file changes: the frame comes back where it was, not at home.
    for _ in range(8):
        report.write_text(report.read_text() + "<!-- -->")
        if wait_for(reloaded, "the frame to reload", seconds=3, fail=False):
            break
    else:
        raise AssertionError("the frame never reloaded")
    assert framed.url.endswith("/figures.html")

def test_a_frame_that_never_reports_ready_says_comments_are_unavailable(show, page, tmp_path):
    # browser reason: a frame holding a non-HTML file, and one whose bridge request is aborted, paint no comments
    site = tmp_path / "site"
    site.mkdir()
    (site / "figures.json").write_text('{"march": 3, "april": 5}')
    link = f'<a {placed(1)} href="figures.json">The figures</a>'
    (site / "report.html").write_text(html_page(line(0, "Sales by month"), link))
    url = show(site / "report.html")
    unavailable = "#av-unavailable"

    def says_so():
        return page.locator(unavailable).is_visible()

    # A page whose bridge reports: a selection is taken, and no such line shows.
    page.goto(url)
    assert passage_on(page, 0) == "Sales by month"
    assert not says_so()

    # A link takes the frame to a file that is not HTML: the content port adds no bridge to it. Esc first: a
    # click made in comment mode does not follow a link.
    page.keyboard.press("Escape")
    click_at(page, at(1, 20))
    wait_for(says_so, "the line once the frame holds a file with no bridge")
    assert "unavailable" in page.locator(unavailable).inner_text()
    # The empty panel's guide to commenting goes while the line says comments cannot be made.
    assert not page.locator("#av-guide").is_visible()

    # The page again, with its bridge file blocked. The shell is a new document, so the line starts hidden.
    page.route("**/__av/bridge.js", lambda route: route.abort())
    page.goto(url)
    wait_for(says_so, "the line once the page has loaded without its bridge")
    assert passage_on(page, 0) is None, "nothing reports a selection"

def test_a_framed_page_keeps_its_local_storage_across_a_reload(page, opened):
    # browser reason: the frame's own origin keeps localStorage across a reload
    # red-first: exempt preservation; a page kept its storage across a reload when it was the top window. This
    # pins that it still does in a frame: the frame's origin is the page's own, and stays the same.
    # A token made on the first load only: the same one after a reload came from the store.
    token = """
      let token = localStorage.getItem("token")
      if (!token) localStorage.setItem("token", token = "token-" + Math.random().toString(36).slice(2))
      document.getElementById("state").textContent = token
    """
    opened(f'<p {placed(0)} id="state"></p>', f'<script type="module">{token}</script>')
    first = passage_on(page, 0)
    assert first.startswith("token-") and len(first) > len("token-")
    page.reload()
    assert wait_for(lambda: passage_on(page, 0), "the page to show its token again") == first

def test_a_cookie_set_by_one_page_is_not_seen_by_another(show, page, tmp_path):
    # browser reason: two real tabs keep their cookies apart by origin
    # red-first: exempt preservation; each page had its own hostname, and so its own cookies, before it ran in
    # a frame. This pins that a frame, on that hostname with another port, keeps them apart and still has them.
    sets = """
      document.cookie = "kept=north; path=/"
      document.cookie = "wide=north; Domain=localhost; path=/"
    """
    reads = 'state.textContent = document.cookie || "no cookies"'
    urls = []
    for name, script in (("north", sets + reads), ("south", reads)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "report.html").write_text(html_page(*shows(0, script)))
        urls.append(show(tmp_path / name / "report.html"))
    # Two tabs of one browser: a second session would be a second browser, with cookies of its own.
    page.goto(urls[0])
    assert "kept=north" in passage_on(page, 0)
    south = page.context.new_page()
    south.goto(urls[1])
    assert wait_for(lambda: passage_on(south, 0), "the second page to show its cookies") == "no cookies"

def test_a_form_in_the_framed_page_submits_inside_the_frame(page, opened):
    # browser reason: a real form submit stays in the sandboxed frame
    # The form sends the page its own address with a field in the query, and the page shows the field.
    form = (
        f'<form {placed(0)} action="report.html"><input type="hidden" name="region" value="north">'
        f'<button style="width:200px;height:{ROW}px">Show the figures</button></form>'
    )
    result = """
      const region = new URLSearchParams(location.search).get("region")
      state.textContent = region ? `Figures for the ${region}` : "No region chosen"
    """
    opened(form, *shows(1, result))
    assert passage_on(page, 1) == "No region chosen"
    page.evaluate("window.openedBeforeTheForm = true")
    # Esc first: a click made in comment mode does not press a button.
    page.keyboard.press("Escape")
    click_at(page, at(0, 20))
    # The row read above is still selected. A click that leaves the selection as it was is a click on the
    # page and no new selection: it brings no comment box.
    assert not box_is_open(page)
    wait_for(lambda: passage_on(page, 1) == "Figures for the north", "the frame to show the form's result")
    assert page.evaluate("window.openedBeforeTheForm === true"), "the shell is the document it was"

def test_a_cold_app_upgrades_in_place_when_it_starts_answering(av_server, page, tmp_path):
    # browser reason: the frame reloads itself in the live shell once its app starts listening
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
    (tmp_path / "project").mkdir()
    page.goto(api_show(url=f"http://127.0.0.1:{port}", project=str(tmp_path / "project")))
    wait_for(lambda: page.locator("#av-unavailable").is_visible(), "the line while the app is not answering")
    page.evaluate("window.openedBeforeTheApp = true")
    with Upstream(port=port) as upstream:
        upstream.answers["/"] = Answer(200, [("Content-Type", "text/html")], html_page(line(0, "Cold app")).encode())
        wait_for(lambda: not page.locator("#av-unavailable").is_visible(), "the frame to upgrade once the app answers")
        assert passage_on(page, 0) == "Cold app"
    assert page.evaluate("window.openedBeforeTheApp === true"), "the shell was not reloaded"

def test_a_bridgeless_app_document_is_left_alone(av_server, page, tmp_path):
    # browser reason: only av's own not-answering page earns a retry; a live bridgeless document stays
    with Upstream() as upstream:
        upstream.answers["/"] = Answer(200, [("Content-Type", "text/html"), ("Content-Encoding", "gzip")],
                                      gzip.compress(html_page(line(0, "No bridge")).encode()))
        (tmp_path / "project").mkdir()
        page.goto(api_show(url=upstream.origin, project=str(tmp_path / "project")))
        wait_for(lambda: page.locator("#av-unavailable").is_visible(), "the line for a bridgeless document")
        page.evaluate("window.loadedOnce = (window.loadedOnce || 0) + 1")
        page.wait_for_timeout(7000)  # past two retry cycles: a retry would have reloaded the frame
        assert page.evaluate("window.loadedOnce") == 1
