"""The page in a real Chrome, driven by agent-browser against an av server the test starts on its
own ports and state directory. What is asserted is what the user and the session see: the panel,
the thread's journal and the session's inbox."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import pytest
from avlib import core, kinds, server, threads

AV = Path(__file__).resolve().parents[2] / "av/av.py"
AGENT_BROWSER = shutil.which("agent-browser")
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def wait_for(read, what, seconds=20, fail=True):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = read()
        if found:
            return found
        time.sleep(0.05)
    if fail:
        raise AssertionError(f"timed out waiting for {what}")
    return None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture()
def short_dir():
    """A unix socket path caps at 104 bytes on macOS; pytest's tmp_path and its HOME are longer."""
    with tempfile.TemporaryDirectory(prefix="av-", dir="/tmp") as path:
        yield Path(path)


@pytest.fixture()
def show(tmp_path, monkeypatch):
    """Binds a file on a server started for this test and returns its page URL. Never `av doc` or
    `av page`: they run macOS `open`, which would raise the user's own browser."""
    api_port = free_port()
    while (page_port := free_port()) != api_port + 1:
        api_port = page_port
    monkeypatch.setenv("AV_PORT", str(api_port))
    token = core.token()  # written before the server starts, so both read the same one
    output = tmp_path / "server.log"
    with output.open("w") as log:
        proc = subprocess.Popen(
            [sys.executable, str(AV), "server", "run"], stdin=subprocess.DEVNULL, stdout=log, stderr=log
        )

    def answering():
        assert proc.poll() is None, f"the av server stopped: {output.read_text()}"
        return server.healthy()

    def bind(path, **session):
        request = urllib.request.Request(
            f"http://{core.HOST}:{api_port}/api/show",
            data=json.dumps({"path": str(path), **session}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            return json.loads(answer.read())["url"]

    try:
        wait_for(answering, "the av server to answer")
        yield bind
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture()
def page(short_dir):
    """Runs one agent-browser command in this test's own session and returns its data."""
    assert AGENT_BROWSER
    session = f"av-{uuid.uuid4().hex[:12]}"
    # No AGENT_BROWSER_* setting of the caller (a profile, a browser to attach to) reaches the test.
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_BROWSER_")}
    env["AGENT_BROWSER_SOCKET_DIR"] = str(short_dir)

    def run(*args):
        return subprocess.run(
            [AGENT_BROWSER, "--session", session, "--json", *args], capture_output=True, text=True, env=env, timeout=90
        )

    def command(*args):
        done = run(*args)
        assert done.returncode == 0, f"agent-browser {' '.join(args)}: {done.stdout}{done.stderr}"
        return json.loads(done.stdout)["data"]

    launched = run("open", "about:blank")
    try:
        if "Auto-launch failed" in launched.stdout:
            pytest.skip(f"missing: a Chrome agent-browser can drive ({json.loads(launched.stdout)['error']})")
        assert launched.returncode == 0, f"agent-browser open: {launched.stdout}{launched.stderr}"
        yield command
    finally:
        closed = run("close")
        assert closed.returncode == 0, f"agent-browser close: {closed.stdout}{closed.stderr}"


@pytest.fixture()
def inbox(tmp_path, short_dir):
    """A Claude session whose inbox socket the test listens on: (the session as /api/show takes it,
    the messages received so far)."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(short_dir / "inbox.sock"))
    listener.listen()
    listener.setblocking(False)
    config = tmp_path / "claude"
    (config / "sessions").mkdir(parents=True)
    (config / "sessions" / f"{os.getpid()}.json").write_text(
        json.dumps({"sessionId": "browser-1", "messagingSocketPath": str(short_dir / "inbox.sock")})
    )

    def received():
        # A post is connect, one line, close, all done before the server answers the page: whatever
        # was posted is already queued here.
        texts: list[str] = []
        while True:
            try:
                conn, _ = listener.accept()
            except BlockingIOError:
                return texts
            conn.settimeout(5)  # an accepted socket inherits the listener's non-blocking mode on macOS
            with conn, conn.makefile() as lines:
                texts += [json.loads(line)["message"]["content"] for line in lines]

    yield {"harness": "claude", "session_id": "browser-1", "config_dir": str(config)}, received
    listener.close()


def comment_on(page, selector, text):
    """Select the word under an inline element, as a double-click does, and draft a comment on it."""
    page("dblclick", selector)
    page("fill", "#av-comment textarea", text)
    page("click", "#av-comment .av-add")


def drafts(page):
    return page("eval", '[...document.querySelectorAll("#av-drafts li")].map((li) => li.innerText)')["result"]


def store_drafts(page, count):
    """Leave `count` drafts in the page's own store, each a copy of the one draft it holds now, and reload so
    the drafts list holds them: a turn's worth of comments made by hand would take a minute."""
    script = f"""(() => {{
      const key = Object.keys(sessionStorage).find((name) => name.startsWith("av-drafts:"))
      const [draft] = JSON.parse(sessionStorage.getItem(key))
      const copies = Array.from({{ length: {count} }}, (_, n) => ({{ ...draft, text: `comment ${{n + 1}}` }}))
      sessionStorage.setItem(key, JSON.stringify(copies))
    }})()"""
    page("eval", script)
    page("reload")
    wait_for(lambda: len(drafts(page)) == count, f"{count} drafts to be listed")


def drag(page, start, end):
    """Press the mouse at one (x, y) of the viewport and release it at another."""
    page("mouse", "move", *map(str, start))
    page("mouse", "down")
    page("mouse", "move", *map(str, end))
    page("mouse", "up")


def after_characters(page, selector, count):
    """The point in the viewport just after the first `count` characters of an element's text."""
    script = f"""(() => {{
      const text = document.querySelector({json.dumps(selector)}).firstChild
      const upTo = document.createRange()
      upTo.setStart(text, 0)
      upTo.setEnd(text, {count})
      const box = upTo.getBoundingClientRect()
      return [box.right, box.top + box.height / 2]
    }})()"""
    return page("eval", script)["result"]


def send_comment(page, doc, text):
    """Comment on what is selected, press Send, and return the one request the journal then holds."""
    page("fill", "#av-comment textarea", text)
    page("click", "#av-comment .av-add")
    page("click", "#av-drafts .av-send-all")
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    [filed] = threads.Thread(server.canonical(str(doc))).requests.values()
    return filed


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_two_comments_drafted_on_a_doc_reach_the_session_as_one_message(show, page, inbox, tmp_path):
    # red-first: exempt preservation; it passed on the client inlined by pages.py and must pass on av/client
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n\nThen review the **beta** step.\n")
    subject = server.canonical(str(doc))
    session, received = inbox
    page("open", show(doc, **session))

    comment_on(page, ".av-doc code", "rename this step")
    comment_on(page, ".av-doc strong", "say who reviews")
    assert len(drafts(page)) == 2
    assert threads.Thread(subject).requests == {}, "a draft is not filed until Send"
    page("click", "#av-drafts .av-send-all")
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")

    filed = list(threads.Thread(subject).requests.values())
    assert [(r.kind, r.args["selection"], r.text) for r in filed] == [
        ("comment", "alpha", "rename this step"),
        ("comment", "beta", "say who reviews"),
    ]
    [message] = received()
    for request in filed:
        assert f"Request {request.id}" in message and request.text in message


def test_a_reload_keeps_the_draft_and_the_comment_being_typed(show, page, tmp_path):
    # Its own directory: the watcher follows everything beside the page, and tmp_path holds the server's state.
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(
        "<html><body><p>Sales rose in <em>March</em> and fell in <strong>April</strong>.</p></body></html>"
    )
    page("open", show(site / "report.html"))
    comment_on(page, "em", "say by how much")
    page("dblclick", "strong")
    # Real key events, so text kept only on blur or on Add would be lost here.
    page("type", "#av-comment textarea", "and say why")

    def box_corner():
        box = page("get", "box", "#av-comment")
        return box["x"], box["y"]

    corner = box_corner()
    page("eval", "window.openedBeforeTheChange = true")

    def reloaded():
        return not page("eval", "window.openedBeforeTheChange === true")["result"]

    # The watcher's first pass over a new page only records its directory, so a change made before
    # that pass goes unseen: change the file again until the page reloads.
    for change in range(8):
        (site / "figures.csv").write_text(f"change {change}\n")
        if wait_for(reloaded, "the page to reload", seconds=3, fail=False):
            break
    else:
        raise AssertionError("the page never reloaded after a file beside it changed")

    wait_for(lambda: len(drafts(page)) == 1, "the draft to be listed again")
    assert '"March"' in drafts(page)[0] and "say by how much" in drafts(page)[0]
    wait_for(lambda: page("is", "visible", "#av-comment")["visible"], "the comment box to come back")
    assert page("get", "value", "#av-comment textarea")["value"] == "and say why"
    assert box_corner() == corner, "the box comes back where it was"
    page("click", "#av-comment .av-add")
    second = wait_for(lambda: drafts(page)[1:], "the second draft")[0]
    assert '"April"' in second and "and say why" in second


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_passage_over_the_cap_is_cut_to_the_cap(show, page, tmp_path):
    # red-first: exempt preservation; the shell cut a passage at this length before, with the number written
    # in it. The number now comes from the page, and a shell that does not cut fails here.
    # Every word differs, so a cut that kept some other part of the paragraph would show.
    paragraph = " ".join(f"word{n:03}" for n in range(90))
    assert len(paragraph) > 500
    doc = tmp_path / "long.md"
    doc.write_text(f"# Long\n\n{paragraph}\n")
    page("open", show(doc))
    # A drag from the paragraph's first character to past its last selects all of it.
    box = page("get", "box", ".av-doc p")
    drag(page, (box["x"] + 1, box["y"] + 5), (box["x"] + box["width"] - 1, box["y"] + box["height"] - 5))
    # The server refuses a passage over the cap and never shortens one, so only the shell can have cut it.
    assert send_comment(page, doc, "split this up").args["selection"] == paragraph[:500]


@pytest.fixture()
def marker_twice(show, page, tmp_path):
    """An open doc of two paragraphs that differ in one word, each with the word "marker" in bold. Its text
    is the two lines with a line break after each, the way cmark-gfm writes blocks."""
    doc = tmp_path / "twice.md"
    doc.write_text("Before one **marker** after one.\n\nBefore two **marker** after two.\n")
    page("open", show(doc))
    return doc


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_comment_on_the_second_occurrence_carries_its_own_context(page, marker_twice):
    page("dblclick", ".av-doc p:nth-of-type(2) strong")
    assert send_comment(page, marker_twice, "which marker is this").args == {
        "selection": "marker",
        "prefix": "Before one marker after one.\nBefore two ",
        "suffix": " after two.\n",
    }


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_selection_across_two_paragraphs_carries_text_before_and_after(page, marker_twice):
    # From between "mar" and "ker" in the first paragraph to the same place in the second.
    first, second = (after_characters(page, f".av-doc p:nth-of-type({n}) strong", 3) for n in (1, 2))
    drag(page, first, second)
    assert send_comment(page, marker_twice, "join these two").args == {
        "selection": "ker after one.\nBefore two mar",
        "prefix": "Before one mar",
        "suffix": "ker after two.\n",
    }


def test_a_selection_across_a_script_on_an_html_page_carries_only_what_is_shown(show, page, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    # Between the two paragraphs: source the browser runs, a paragraph that is not rendered and one that is
    # invisible. The span around "text" has no box of its own, and its text is shown all the same.
    (site / "report.html").write_text(
        "<html><body>"
        '<p id="first">Intro <span style="display: contents">text</span> here.</p>'
        "<script>var hiddenChartCode = 1;</script>"
        "<style>.chart { color: teal; }</style>"
        "<p hidden>Kept for later.</p>"
        '<p style="visibility: hidden">Seen on hover.</p>'
        '<p id="second">Outro text <em>here</em>.</p>'
        "</body></html>"
    )
    page("open", show(site / "report.html"))
    # The comment box is open from an earlier selection, as it is when the user selects again.
    page("dblclick", "em")
    wait_for(lambda: page("is", "visible", "#av-comment")["visible"], "the comment box to open")
    drag(page, after_characters(page, "#first", 6), after_characters(page, "#second", 5))
    filed = send_comment(page, site / "report.html", "say what changed").args
    assert filed["selection"] == "text here.Outro"
    assert filed["prefix"] == "Intro "
    # av's stylesheet, panel and comment box follow the page's text in the same body. Nothing of them is
    # left but the line breaks between their elements.
    assert filed["suffix"].rstrip() == " text here."


TURN = kinds.TURN_CAP  # the most requests the registry takes in one turn
PANEL_LINE = "#av-failed"  # the one line the panel has for what went wrong
# Whether that line is drawn inside the window.
LINE_IN_VIEW = """(() => {
  const line = document.querySelector("#av-failed").getBoundingClientRect()
  return line.height > 0 && line.top >= 0 && line.bottom <= innerHeight
})()"""


@pytest.fixture()
def report_page(show, page, tmp_path):
    """An open HTML page with one word in italics and one in bold: the file it was opened from."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(
        "<html><body><p>Sales rose in <em>March</em> and fell in <strong>April</strong>.</p></body></html>"
    )
    page("open", show(site / "report.html"))
    return site / "report.html"


def test_a_full_turn_refuses_another_draft_and_says_so(page, report_page):
    comment_on(page, "em", "say by how much")
    store_drafts(page, TURN - 1)
    comment_on(page, "em", "the last one a turn holds")
    assert len(drafts(page)) == TURN

    page("dblclick", "strong")
    page("fill", "#av-comment textarea", "one too many")
    page("click", "#av-comment .av-add")
    assert len(drafts(page)) == TURN, "no draft is added to a full turn"
    assert page("is", "visible", PANEL_LINE)["visible"]
    line = page("get", "text", PANEL_LINE)["text"]
    assert "full" in line and str(TURN) in line
    assert page("eval", LINE_IN_VIEW)["result"], "a drafts list longer than its box does not push the line out of the window"
    assert page("is", "visible", "#av-comment")["visible"]
    assert page("get", "value", "#av-comment textarea")["value"] == "one too many"

    # The way out the line names: with one draft removed, the comment still in the box is added.
    page("click", "#av-drafts .av-drop")
    assert not page("is", "visible", PANEL_LINE)["visible"], "the turn is no longer full"
    page("click", "#av-comment .av-add")
    assert len(drafts(page)) == TURN
    assert '"April"' in drafts(page)[-1] and "one too many" in drafts(page)[-1]


def test_a_refused_send_shows_the_servers_reason(page, report_page):
    # More drafts than a turn holds: the page no longer lets that many be added, but its store can hold them.
    comment_on(page, "em", "say by how much")
    store_drafts(page, TURN + 1)
    page("click", "#av-drafts .av-send-all")
    wait_for(lambda: page("is", "visible", PANEL_LINE)["visible"], "the line that says the send failed")
    line = page("get", "text", PANEL_LINE)["text"]
    # The registry's own words for a turn over its cap.
    assert line.startswith(f"Not sent: one turn holds at most {TURN} requests.")
    assert "send again" not in line, "the same drafts would be refused again"
    assert len(drafts(page)) == TURN + 1, "every draft is kept"
    assert threads.Thread(server.canonical(str(report_page))).requests == {}

    # With one draft removed the turn fits, and the same Send goes through.
    page("click", "#av-drafts .av-drop")
    page("click", "#av-drafts .av-send-all")
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    assert len(threads.Thread(server.canonical(str(report_page))).requests) == TURN


def test_a_send_nothing_answers_keeps_the_drafts_and_says_to_send_again(page, report_page):
    # red-first: exempt preservation; a send that got no answer read this way before, when a refused send
    # read the same. Only the refused one changed.
    comment_on(page, "em", "say by how much")
    page("network", "route", "**/request", "--abort")  # the post is dropped before it reaches the server
    page("click", "#av-drafts .av-send-all")
    wait_for(lambda: page("is", "visible", PANEL_LINE)["visible"], "the line that says the send failed")
    line = page("get", "text", PANEL_LINE)["text"]
    assert line.startswith("Not sent: ") and "send again" in line
    assert len(drafts(page)) == 1, "the draft is kept"


def test_a_chat_message_nothing_answers_goes_back_in_its_box(page, report_page):
    subject = server.canonical(str(report_page))
    page("network", "route", "**/request", "--abort")  # the post is dropped before it reaches the server
    page("fill", "#av-input", "add the totals")
    page("click", "#av-form button")
    wait_for(lambda: page("is", "visible", PANEL_LINE)["visible"], "the line that says the send failed")
    line = page("get", "text", PANEL_LINE)["text"]
    assert line.startswith("Not sent: ") and "send again" in line
    assert page("get", "value", "#av-input")["value"] == "add the totals", "the message is not lost"
    assert threads.Thread(subject).requests == {}

    # The same Send goes through once the server answers, and the line goes with it.
    page("network", "unroute", "**/request")
    page("click", "#av-form button")
    [filed] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the message to be filed")
    assert (filed.kind, filed.text) == ("chat", "add the totals")
    assert not page("is", "visible", PANEL_LINE)["visible"]
    assert page("get", "value", "#av-input")["value"] == ""


def test_a_comment_sent_now_that_nothing_answers_stays_in_its_box(page, report_page):
    subject = server.canonical(str(report_page))
    page("dblclick", "em")
    page("fill", "#av-comment textarea", "say by how much")
    page("network", "route", "**/request", "--abort")
    page("click", "#av-comment .av-now")
    wait_for(lambda: page("is", "visible", PANEL_LINE)["visible"], "the line that says the send failed")
    line = page("get", "text", PANEL_LINE)["text"]
    assert line.startswith("Not sent: ") and "send again" in line
    assert page("is", "visible", "#av-comment")["visible"], "the box stays open"
    assert page("get", "value", "#av-comment textarea")["value"] == "say by how much"
    assert threads.Thread(subject).requests == {}

    page("network", "unroute", "**/request")
    page("click", "#av-comment .av-now")
    [filed] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the comment to be filed")
    assert (filed.kind, filed.args["selection"], filed.text) == ("comment", "March", "say by how much")
    wait_for(lambda: not page("is", "visible", "#av-comment")["visible"], "the box to close once the server took it")
    assert not page("is", "visible", PANEL_LINE)["visible"]


def test_requests_are_labelled_by_kind_and_the_text_fields_stop_at_the_text_cap(show, page, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text("<html><body><p>Sales rose in <em>March</em>.</p></body></html>")
    page("open", show(site / "report.html"))
    fields = '[...document.querySelectorAll("#av-input, #av-comment textarea")].map((field) => field.maxLength)'
    assert page("eval", fields)["result"] == [10_000, 10_000]
    page("fill", "#av-input", "add the totals")
    page("click", "#av-form button")
    page("dblclick", "em")
    page("fill", "#av-comment textarea", "say by how much")
    page("click", "#av-comment .av-now")
    # The label is the text before the request's status tag.
    labels = '[...document.querySelectorAll("#av-entries .av-meta")].map((meta) => meta.firstChild.textContent.trim())'
    wait_for(lambda: len(page("eval", labels)["result"]) == 2, "both requests to be listed")
    assert page("eval", labels)["result"] == ["you", "comment"]


# What the browser computed for the fixture doc, in pixels.
# The four sides of a box run top, right, bottom, left.
LAYOUT = """(() => {
  const doc = document.querySelector(".av-doc")
  const sides = ["top", "right", "bottom", "left"]
  const style = (element, property) => getComputedStyle(element).getPropertyValue(property)
  const px = (element, property) => parseFloat(style(element, property))
  // The width of a border that is drawn as a solid line, and 0 for any other.
  const solid = (element, side) =>
    style(element, `border-${side}-style`) === "solid" ? px(element, `border-${side}-width`) : 0
  const each = (selector, read) =>
    [...doc.querySelectorAll(selector)].map((element) => [element.tagName, read(element)])
  return {
    rules: each("h1, h2", (heading) => solid(heading, "bottom")),
    cells: each("th, td", (cell) => sides.map((side) => solid(cell, side))),
    code: each("pre", (block) => sides.map((side) => px(block, `padding-${side}`))),
    limit: px(doc, "max-width") || 0,  // no limit computes to "none"
    room: innerWidth - document.querySelector("#av-panel").getBoundingClientRect().width,
    widest: Math.max(...[...doc.children].map((block) => block.getBoundingClientRect().width)),
  }
})()"""


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_markdown_doc_is_laid_out_like_github(show, page):
    page("open", show(Path(__file__).parent / "fixtures/markdown-elements.md"))
    page("set", "viewport", "1800", "1000")
    seen = page("eval", LAYOUT)["result"]

    assert [tag for tag, _ in seen["rules"]] == ["H1", "H2", "H2"]
    assert all(rule > 0 for _, rule in seen["rules"]), f"a solid rule under each heading: {seen['rules']}"
    assert {tag for tag, _ in seen["cells"]} == {"TH", "TD"}
    assert all(min(borders) > 0 for _, borders in seen["cells"]), f"a border on every side: {seen['cells']}"
    [(_, padding)] = seen["code"]
    assert min(padding) > 0, f"padding on every side of the code block: {padding}"
    # The window has more room for the doc than its limit, and no block is wider than the limit.
    assert 0 < seen["limit"] < seen["room"], f"a content limit narrower than the window: {seen}"
    assert 0 < seen["widest"] <= seen["limit"], f"the content stays within the limit: {seen}"
