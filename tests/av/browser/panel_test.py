"""The panel in a real Chrome: the drafts list, a failed send, the fold and the resize handle. Every
test names with `# browser reason:` the one assertion a component or route test cannot make."""

import json
import os
import shutil
import urllib.parse

import pytest
from avlib import deliver, diff, kinds, threads
from browser_support import (
    PANEL_LINE,
    api_post,
    html_page,
    line,
    wait_for,
)
from page_support import (
    APRIL,
    MARCH,
    box_is_open,
    comment_mode,
    comment_on,
    comment_on_row,
    drafts,
    drag,
    picking,
    select_row,
    store_drafts,
)

pytestmark = pytest.mark.e2e


TURN = kinds.TURN_CAP  # the most requests the registry takes in one turn


# Where an element of the panel is. `inside`: its rectangle lies in the panel's, cut to the window. `seen`: it
# is what is found just inside the middle of each of its edges. A box that scrolls can cut an element off and
# leave its rectangle inside the panel, under what lies below that box; then something else is found there.
WHERE = """((selector) => {
  const element = document.querySelector(selector)
  const box = element.getBoundingClientRect()
  const panel = document.querySelector("#av-panel").getBoundingClientRect()
  const inside = box.height > 0 &&
    box.top >= Math.max(panel.top, 0) && box.bottom <= Math.min(panel.bottom, innerHeight) &&
    box.left >= Math.max(panel.left, 0) && box.right <= Math.min(panel.right, innerWidth)
  const [x, y] = [(box.left + box.right) / 2, (box.top + box.bottom) / 2]
  const edges = [[x, box.top + 1], [x, box.bottom - 1], [box.left + 1, y], [box.right - 1, y]]
  return { inside, seen: edges.every(([x, y]) => element.contains(document.elementFromPoint(x, y))) }
})"""


IN_VIEW = {"inside": True, "seen": True}


def where(page, selector):
    return page.evaluate(f"{WHERE}({json.dumps(selector)})")


def test_failed_theme_post_surfaced(page, report_page):
    # browser reason: the shell's status line carries a theme post the server refused
    page.route("**/theme", lambda route: route.fulfill(status=500, body="no"))
    page.locator("#av-theme").click()
    wait_for(lambda: "not saved" in page.locator("#av-failed").inner_text(), "the theme's failure in the status line")


def test_a_full_turn_refuses_another_draft_and_says_so(page, report_page):
    # browser reason: the line and the comment box both stay inside the painted panel
    comment_on_row(page, MARCH, "say by how much")
    store_drafts(page, TURN - 1)
    comment_on_row(page, MARCH, "the last one a turn holds")
    assert len(drafts(page)) == TURN

    comment_on_row(page, APRIL, "one too many")
    assert len(drafts(page)) == TURN, "no draft is added to a full turn"
    assert page.locator(PANEL_LINE).is_visible()
    line = page.locator(PANEL_LINE).inner_text()
    assert "full" in line and str(TURN) in line
    assert where(page, PANEL_LINE) == IN_VIEW, "the line is below a list far longer than its box"
    assert page.locator("#av-comment").is_visible()
    assert page.locator("#av-comment textarea").input_value() == "one too many"

    # The way out the line names: with one draft removed, the comment still in the box is added.
    page.locator("#av-drafts .av-drop").first.click()
    assert not page.locator(PANEL_LINE).is_visible(), "the turn is no longer full"
    page.locator("#av-comment .av-add").click()
    assert len(drafts(page)) == TURN
    assert '"April"' in drafts(page)[-1] and "one too many" in drafts(page)[-1]


def test_the_send_button_stays_in_view_under_the_line_that_says_what_went_wrong(page, report_page):
    # browser reason: the Send button's rectangle stays in view under a drafts list far taller than its box
    send = "#av-drafts .av-send-all"
    comment_on_row(page, MARCH, "say by how much")
    store_drafts(page, TURN)  # a list many times as tall as the box it is in

    # A full turn takes no more: the line says so.
    comment_on_row(page, APRIL, "one too many")
    assert "full" in page.locator(PANEL_LINE).inner_text()
    assert (where(page, PANEL_LINE), where(page, send)) == (IN_VIEW, IN_VIEW)

    # Nothing answers the send: the line says the comments were not sent.
    page.route("**/request", lambda route: route.abort())
    page.locator(send).click()
    wait_for(lambda: "Not sent" in page.locator(PANEL_LINE).inner_text(), "the line that says the send failed")
    assert (where(page, PANEL_LINE), where(page, send)) == (IN_VIEW, IN_VIEW)


def test_a_refused_send_shows_the_servers_reason(page, report_page):
    # browser reason: a refused send leaves its drafts listed and the server's words in the panel
    # red-first: exempt preservation; what it checks is as it was. Only the way it selects changed: by a place
    # on the page, not by a selector.
    # More drafts than a turn holds: the page no longer lets that many be added, but its store can hold them.
    comment_on_row(page, MARCH, "say by how much")
    store_drafts(page, TURN + 1)
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: page.locator(PANEL_LINE).is_visible(), "the line that says the send failed")
    line = page.locator(PANEL_LINE).inner_text()
    # The registry's own words for a turn over its cap.
    assert line.startswith(f"Not sent: one turn holds at most {TURN} requests.")
    assert "send again" not in line, "the same drafts would be refused again"
    assert len(drafts(page)) == TURN + 1, "every draft is kept"
    assert threads.Thread(deliver.canonical(str(report_page))).requests == {}

    # With one draft removed the turn fits, and the same Send goes through.
    page.locator("#av-drafts .av-drop").first.click()
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    assert len(threads.Thread(deliver.canonical(str(report_page))).requests) == TURN


def test_a_send_nothing_answers_keeps_the_drafts_and_says_to_send_again(page, report_page):
    # browser reason: a request the browser drops leaves the drafts listed
    # red-first: exempt preservation; a send that got no answer read this way before, when a refused send
    # read the same. Only the refused one changed.
    comment_on_row(page, MARCH, "say by how much")
    page.route("**/request", lambda route: route.abort())  # the post is dropped before it reaches the server
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: page.locator(PANEL_LINE).is_visible(), "the line that says the send failed")
    line = page.locator(PANEL_LINE).inner_text()
    assert line.startswith("Not sent: ") and "send again" in line
    assert len(drafts(page)) == 1, "the draft is kept"


def test_a_chat_message_nothing_answers_goes_back_in_its_box(page, report_page):
    # browser reason: a dropped chat POST leaves the typed text in its box
    subject = deliver.canonical(str(report_page))
    page.route("**/request", lambda route: route.abort())  # the post is dropped before it reaches the server
    page.locator("#av-input").fill("add the totals")
    page.locator("#av-form button").click()
    wait_for(lambda: page.locator(PANEL_LINE).is_visible(), "the line that says the send failed")
    line = page.locator(PANEL_LINE).inner_text()
    assert line.startswith("Not sent: ") and "send again" in line
    assert page.locator("#av-input").input_value() == "add the totals", "the message is not lost"
    assert threads.Thread(subject).requests == {}

    # The same Send goes through once the server answers, and the line goes with it.
    page.unroute("**/request")
    page.locator("#av-form button").click()
    [filed] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the message to be filed")
    assert (filed.kind, filed.text) == ("chat", "add the totals")
    assert not page.locator(PANEL_LINE).is_visible()
    assert page.locator("#av-input").input_value() == ""


def test_a_comment_sent_now_that_nothing_answers_stays_in_its_box(page, report_page):
    # browser reason: a dropped comment POST leaves the box open with its text
    subject = deliver.canonical(str(report_page))
    select_row(page, MARCH)
    page.locator("#av-comment textarea").fill("say by how much")
    page.route("**/request", lambda route: route.abort())
    page.locator("#av-comment .av-now").click()
    wait_for(lambda: page.locator(PANEL_LINE).is_visible(), "the line that says the send failed")
    line = page.locator(PANEL_LINE).inner_text()
    assert line.startswith("Not sent: ") and "send again" in line
    assert page.locator("#av-comment").is_visible(), "the box stays open"
    assert page.locator("#av-comment textarea").input_value() == "say by how much"
    assert threads.Thread(subject).requests == {}

    page.unroute("**/request")
    page.locator("#av-comment .av-now").click()
    [filed] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the comment to be filed")
    assert (filed.kind, filed.args["selection"], filed.text) == ("comment", "March", "say by how much")
    wait_for(lambda: not page.locator("#av-comment").is_visible(), "the box to close once the server took it")
    assert not page.locator(PANEL_LINE).is_visible()


def test_pull_harness_comment_held_not_sent(page, show, tmp_path):
    # browser reason: the painted tag and held banner of a comment filed on a pull harness's page
    site = tmp_path / "site"
    site.mkdir()
    target = site / "report.html"
    target.write_text(html_page(line(0, "Sales by month"), line(MARCH, "March")))
    # A pull harness bound for real: freebuff takes requests at its turn boundaries, never by a post.
    page.goto(show(target, harness="freebuff", session_id="freebuff-test", pid=os.getpid()))
    comment_mode(page)
    select_row(page, MARCH)
    page.locator("#av-comment textarea").fill("say by how much")
    page.locator("#av-comment .av-now").click()
    tag = page.locator("#av-entries [data-req]").first
    wait_for(lambda: tag.inner_text() == "held to next turn", "the tag to say held to next turn")
    assert "sent" not in tag.inner_text()
    # The age is the filing time, kept as it is however the hook later records the request.
    assert tag.get_attribute("title").startswith("Filed ")
    held = page.locator("#av-held")
    assert held.is_visible() and "next turn" in held.inner_text()
    # The held banner takes the guide's place: the panel no longer says how to begin.
    assert not page.locator("#av-guide").is_visible()


def test_a_dead_pull_harness_still_shows_held(page, show, tmp_path):
    # browser reason: the painted tag and banner when the pull harness's process is gone
    site = tmp_path / "site"
    site.mkdir()
    target = site / "report.html"
    target.write_text(html_page(line(0, "Sales by month"), line(MARCH, "March")))
    # A row the server keeps, with a pid no process has: unreachable, still a pull harness.
    page.goto(show(target, harness="freebuff", session_id="freebuff-dead", pid=2**31 - 1))
    comment_mode(page)
    select_row(page, MARCH)
    page.locator("#av-comment textarea").fill("say by how much")
    page.locator("#av-comment .av-now").click()
    tag = page.locator("#av-entries [data-req]").first
    wait_for(lambda: tag.inner_text() == "held to next turn", "the tag to say held to next turn")
    assert page.locator("#av-held").is_visible(), "the banner follows the harness, not the dead process"


def test_bridge_never_arrived_diagnoses_hop(show, page, tmp_path):
    # browser reason: the frame's content port is cut off while the shell port still answers
    site = tmp_path / "site"
    site.mkdir()
    target = site / "report.html"
    target.write_text(html_page(line(0, "Sales by month")))
    url = show(target)
    content = urllib.parse.urlsplit(url).port + 1
    page.route(f"http://*:{content}/**", lambda route: route.abort())
    page.goto(url)
    unavailable = page.locator("#av-unavailable")
    wait_for(lambda: unavailable.is_visible(), "the line once the bridge never arrives", seconds=5)
    text = unavailable.inner_text()
    assert str(content) in text, text
    assert "content port" in text and "dt remote" in text, text


def test_requests_are_labelled_by_kind_and_the_text_fields_stop_at_the_text_cap(page, report_page):
    # browser reason: the rendered entries' labels and the fields' own maxLength
    # red-first: exempt preservation; what it checks is as it was. Only the way it selects changed: by a place
    # on the page, not by a selector.
    fields = '[...document.querySelectorAll("#av-input, #av-comment textarea")].map((field) => field.maxLength)'
    assert page.evaluate(fields) == [10_000, 10_000]
    page.locator("#av-input").fill("add the totals")
    page.locator("#av-form button").click()
    select_row(page, MARCH)
    page.locator("#av-comment textarea").fill("say by how much")
    page.locator("#av-comment .av-now").click()
    # The label is the text before the request's status tag.
    labels = '[...document.querySelectorAll("#av-entries .av-meta")].map((meta) => meta.firstChild.textContent.trim())'
    wait_for(lambda: len(page.evaluate(labels)) == 2, "both requests to be listed")
    assert page.evaluate(labels) == ["you", "comment"]


# One file with one changed line, enough for a real diff page.
DIFF = """diff --git a/plan.md b/plan.md
index 1111111..2222222 100644
--- a/plan.md
+++ b/plan.md
@@ -1,3 +1,3 @@
 # Plan
-Shipping soon.
+Shipping today.
 Keep it.
"""


def test_thread_reply_in_place_diff(show, page, tmp_path):
    # browser reason: the Reply button of a painted panel entry, and the reply it files
    target = tmp_path / "diff.html"
    target.write_text(diff.page(diff.parse(DIFF), "git diff", "repo on main"))
    page.goto(show(target))
    assert not page.locator("#av-reply-to").is_visible(), "the reply line starts hidden"
    subject = deliver.canonical(str(target))
    page.locator("#av-input").fill("is the date right?")
    page.locator("#av-form button").click()
    [first] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the message to be filed")
    entry = page.locator(f'[data-req-entry="{first.id}"]')
    entry.get_by_role("button", name="Reply").click()
    assert page.locator("#av-reply-to").is_visible()
    assert "Replying to your message" in page.locator("#av-reply-to").inner_text()
    page.locator("#av-input").fill("it ships today")
    page.locator("#av-form button").click()
    reply = wait_for(lambda: list(threads.Thread(subject).requests.values())[1:] or None, "the reply to be filed")[0]
    assert reply.reply_to == first.id
    wait_for(lambda: "it ships today" in page.locator("#av-entries").inner_text(), "the reply to be listed in the thread")
    wait_for(lambda: not page.locator("#av-reply-to").is_visible(), "the reply line to hide once filed")
    # Cancel puts it away too: an inline display would keep an empty row on screen.
    page.locator(f'[data-req-entry="{first.id}"]').get_by_role("button", name="Reply").click()
    assert page.locator("#av-reply-to").is_visible()
    page.locator("#av-reply-to").get_by_role("button", name="Cancel").click()
    assert not page.locator("#av-reply-to").is_visible(), "Cancel hides the reply line"


def test_thread_entry_resolves_and_reopens_in_place(show, page, tmp_path):
    # browser reason: the Resolve/Reopen toggle of a painted panel entry, and what it folds
    target = tmp_path / "diff.html"
    target.write_text(diff.page(diff.parse(DIFF), "git diff", "repo on main"))
    page.goto(show(target))
    subject = deliver.canonical(str(target))
    page.locator("#av-input").fill("is the date right?")
    page.locator("#av-form button").click()
    [first] = wait_for(lambda: list(threads.Thread(subject).requests.values()), "the message to be filed")
    entry = page.locator(f'[data-req-entry="{first.id}"]')
    toggle = entry.locator(".av-toggle")
    assert toggle.inner_text() == "Resolve"
    toggle.click()
    wait_for(lambda: toggle.inner_text() == "Reopen", "the toggle to offer Reopen")
    assert entry.locator(".av-text").is_hidden(), "a resolved entry keeps its row and folds its words"
    toggle.click()
    wait_for(lambda: toggle.inner_text() == "Resolve", "the toggle to offer Resolve again")
    assert entry.locator(".av-text").is_visible()


def panel_width(page) -> float:
    return page.evaluate('document.querySelector("#av-panel").getBoundingClientRect().width')


def fold_button(page) -> tuple[str, ...]:
    """What the panel's fold button says: whether the panel is open, and where a press leads."""
    return tuple(page.locator("#av-fold").get_attribute(name) for name in ("aria-expanded", "aria-label"))


def test_picking_banner_and_crosshair(page, report_page):
    # browser reason: the framed page's painted cursor, and the banner while comment mode is on
    banner = "#av-picking"
    assert picking(page)
    assert page.locator(banner).is_visible()
    assert "Picking" in page.locator(banner).inner_text()
    frame = page.frame_locator(".av-frame")
    cursor = "el => getComputedStyle(el).cursor"
    assert wait_for(lambda: frame.locator("html").evaluate(cursor) == "crosshair", "the frame's crosshair cursor")
    page.keyboard.press("Escape")
    assert wait_for(lambda: not picking(page), "Esc to leave picking")
    assert not page.locator(banner).is_visible()
    assert wait_for(lambda: frame.locator("html").evaluate(cursor) != "crosshair", "the frame's own cursor")


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_fold_button_folds_the_panel_to_a_rail_and_a_reload_keeps_the_choice(show, page, tmp_path):
    # browser reason: the panel's painted width and the width the doc gains
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(show(doc))
    doc_width = 'document.querySelector(".av-doc").getBoundingClientRect().width'
    beside_the_panel = page.evaluate(doc_width)
    # The stylesheet's default of 30vw, 384px of a 1280px window, and the panel's one-pixel border.
    assert (panel_width(page), fold_button(page)) == (385, ("true", "Hide the panel"))
    page.locator("#av-fold").click()
    # A rail: the button alone, and the width the panel had goes to the doc.
    assert panel_width(page) < 50 and fold_button(page) == ("false", "Show the panel")
    assert not page.locator("#av-status").is_visible()
    assert page.evaluate(doc_width) > beside_the_panel
    page.reload()
    wait_for(lambda: fold_button(page)[0] == "false", "the reload to keep the panel folded")
    assert panel_width(page) < 50
    page.locator("#av-fold").click()
    assert (panel_width(page), fold_button(page)) == (385, ("true", "Hide the panel"))
    assert page.locator("#av-status").is_visible()
    # The edge says where it is now, not where the rail was: 384 of 1280 pixels.
    assert page.locator("#av-size").get_attribute("aria-valuenow") == "30"
    # A page opened without the panel has no rail either.
    page.goto(show(doc) + "?chat=off")
    assert not page.locator("#av-fold").is_visible()


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_folded_panel_opens_for_a_draft_and_for_the_line_that_says_what_went_wrong(show, page, tmp_path):
    # browser reason: a folded panel opens itself for a draft and for a failure line
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n\nThen review the **beta** step.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(show(doc))
    page.locator("#av-fold").click()
    # `c` turns comment mode on with the panel folded: its toggle is out of sight, not out of use.
    page.keyboard.press("c")
    assert picking(page)
    comment_on(page, ".av-doc code", "name the owner")
    # The draft waits in the panel, with the button that sends it: the panel opens to show both.
    wait_for(lambda: fold_button(page)[0] == "true", "the panel to open for the draft")
    assert page.locator("#av-drafts .av-send-all").is_visible()
    # A reload brings the draft back from the page's store, into a panel kept folded: it opens for it again.
    page.locator("#av-fold").click()
    page.reload()
    wait_for(lambda: len(drafts(page)) == 1, "the reload to bring the draft back")
    assert fold_button(page)[0] == "true"
    comment_mode(page)
    # Folded again by hand, it stays folded until it has something new to say: here, that nothing answered.
    page.locator("#av-fold").click()
    assert fold_button(page)[0] == "false"
    page.route("**/request", lambda route: route.abort())
    page.locator(".av-doc strong").dblclick()
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.locator("#av-comment textarea").fill("and the reviewer")
    page.locator("#av-comment .av-now").click()
    wait_for(lambda: fold_button(page)[0] == "true", "the panel to open for the line that says the send failed")
    assert "Not sent" in page.locator(PANEL_LINE).inner_text()


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_an_answer_that_arrives_while_the_panel_is_folded_marks_the_fold_button(show, page, tmp_path):
    # browser reason: a live answer from the event stream paints a dot on the folded button
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(show(doc))
    page.locator("#av-fold").click()
    assert fold_button(page) == ("false", "Show the panel")
    mark = 'getComputedStyle(document.querySelector("#av-fold"), "::after").content'
    assert page.evaluate(mark) == "none"
    api_post("/api/respond", path=str(doc), phase="reply", ids=[], text="Shipped.")
    answered = ("false", "Show the panel: the agent answered")
    wait_for(lambda: fold_button(page) == answered, "the fold button to say the agent answered")
    assert page.evaluate(mark) != "none", "a dot on the button, for who reads no label"
    page.locator("#av-fold").click()
    assert fold_button(page) == ("true", "Hide the panel")
    assert "Shipped." in page.locator("#av-entries").inner_text()
    # Read now: folded again the button has no mark, and a reload, which replays the thread, adds none.
    page.locator("#av-fold").click()
    assert fold_button(page) == ("false", "Show the panel")
    page.reload()
    replayed = 'document.querySelector("#av-entries").textContent'
    wait_for(lambda: "Shipped." in page.evaluate(replayed), "the thread to be replayed")
    assert fold_button(page) == ("false", "Show the panel") and page.evaluate(mark) == "none"


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_window_too_narrow_for_both_opens_with_the_panel_folded_until_the_user_chooses(show, page, tmp_path):
    # browser reason: the viewport's width decides whether the panel opens
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.set_viewport_size({"width": 600, "height": 800})
    page.goto(show(doc))
    # No choice yet: 600px holds the page or the panel, not both, so the page gets it.
    assert fold_button(page) == ("false", "Show the panel")
    # With no choice made the panel follows the window.
    page.set_viewport_size({"width": 1280, "height": 800})
    wait_for(lambda: fold_button(page)[0] == "true", "the panel to open in a wide window")
    page.set_viewport_size({"width": 600, "height": 800})
    wait_for(lambda: fold_button(page)[0] == "false", "the panel to fold in a narrow window")
    # Opened by hand in the narrow window, it stays open there, and a reload keeps that.
    page.locator("#av-fold").click()
    page.reload()
    wait_for(lambda: page.locator("#av-status").is_visible(), "the reloaded page to show the panel")
    assert fold_button(page)[0] == "true"
    # Folded by hand, the choice is what the width gives anyway: forgotten, and the window is followed again.
    page.locator("#av-fold").click()
    page.set_viewport_size({"width": 1280, "height": 800})
    wait_for(lambda: fold_button(page)[0] == "true", "the panel to follow the window again")


def panel_edge(page) -> tuple[int, int]:
    """A point on the panel's left edge, half way down an 800px window: where its resize handle is."""
    return round(page.evaluate("innerWidth") - panel_width(page)), 400


def is_about(width, expected) -> bool:
    """Within the panel's one-pixel border and a rounded pointer position."""
    return abs(width - expected) <= 2


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_panels_edge_is_dragged_or_moved_by_arrow_keys_and_a_reload_keeps_the_width(show, page, tmp_path):
    # browser reason: a real drag and real arrow keys move the painted edge
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(show(doc))
    # The edge follows the pointer: released 480px from the window's right side, the panel is that wide.
    drag(page, panel_edge(page), (800, 400))
    assert is_about(panel_width(page), 480), panel_width(page)
    page.reload()
    wait_for(lambda: is_about(panel_width(page), 480), "the reload to keep the panel's width")
    # Neither side is dragged away: the page keeps 200px and the panel 240px.
    drag(page, panel_edge(page), (10, 400))
    assert is_about(panel_width(page), 1080), panel_width(page)
    # The width kept is the one the panel got, not the one asked for: a wider window shows the same panel.
    page.set_viewport_size({"width": 1600, "height": 800})
    assert is_about(panel_width(page), 1080), panel_width(page)
    page.set_viewport_size({"width": 1280, "height": 800})
    drag(page, panel_edge(page), (1275, 400))
    assert is_about(panel_width(page), 240), panel_width(page)
    # From the keyboard the edge moves 16px a press: left widens the panel, right narrows it.
    page.locator("#av-size").focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    assert is_about(panel_width(page), 272), panel_width(page)
    page.keyboard.press("ArrowRight")
    assert is_about(panel_width(page), 256), panel_width(page)
    # The handle says where it is as a share of the window: 256 of 1280 pixels.
    assert page.locator("#av-size").get_attribute("aria-valuenow") == "20"


def test_the_panels_edge_is_dragged_over_a_framed_page(page, report_page):
    # browser reason: the pointer crosses a cross-origin frame and the edge still follows
    # The pointer crosses the frame, a window of another origin: the edge still follows it.
    page.set_viewport_size({"width": 1280, "height": 800})
    drag(page, panel_edge(page), (800, 400))
    assert is_about(panel_width(page), 480), panel_width(page)
    frame_width = page.evaluate('document.querySelector(".av-frame").getBoundingClientRect().width')
    assert is_about(frame_width, 800), frame_width


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_reopen_same_file_keeps_panel_state(show, page, tmp_path):
    # browser reason: a real drag, fold and draft survive a second opening of the same file
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    url = show(doc)
    page.goto(url)
    drag(page, panel_edge(page), (800, 400))
    assert is_about(panel_width(page), 480), panel_width(page)
    page.locator("#av-fold").click()
    assert fold_button(page)[0] == "false"
    # Reopening the same file answers the same page id and URL, and the width and fold are kept.
    again = show(doc)
    assert again == url
    page.goto(again)
    wait_for(lambda: fold_button(page)[0] == "false", "the panel's fold to be kept")
    page.locator("#av-fold").click()
    wait_for(lambda: is_about(panel_width(page), 480), "the panel's width to be kept")
    # Comment mode works with the panel folded: the toggle is out of sight, not out of use.
    page.keyboard.press("c")
    comment_on(page, ".av-doc code", "name the owner")
    # The draft opens the panel to show it: folded again, the draft is kept too.
    wait_for(lambda: fold_button(page)[0] == "true", "the panel to open for the draft")
    page.locator("#av-fold").click()
    assert fold_button(page)[0] == "false"
    page.goto(show(doc))
    wait_for(lambda: len(drafts(page)) == 1, "the draft to be kept")
    # A draft opens a folded panel, so it is shown; the width is still the one dragged.
    assert fold_button(page)[0] == "true" and is_about(panel_width(page), 480)


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_narrow_window_badges_a_draft_instead_of_unfolding(show, page, tmp_path):
    # browser reason: the count painted on the folded rail's fold button
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n")
    page.set_viewport_size({"width": 600, "height": 800})
    page.goto(show(doc))
    # No room for panel and page: the page gets the width, and the panel is a rail.
    assert fold_button(page)[0] == "false"
    page.keyboard.press("c")
    comment_on(page, ".av-doc code", "name the owner")
    wait_for(lambda: page.locator("#av-fold").get_attribute("data-badge") == "1", "the fold button to badge the draft")
    assert fold_button(page) == ("false", "Show the panel: 1 draft")
    assert not page.locator("#av-drafts").is_visible()


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_two_tabs_of_one_file_keep_their_own_panel_width(show, page, tmp_path):
    # browser reason: two real tabs, each dragged and reloaded
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.set_viewport_size({"width": 1280, "height": 800})
    url = show(doc)
    page.goto(url)
    other = page.context.new_page()
    try:
        other.set_viewport_size({"width": 1280, "height": 800})
        other.goto(url)
        drag(page, panel_edge(page), (800, 400))
        drag(other, panel_edge(other), (1000, 400))
        assert is_about(panel_width(page), 480), panel_width(page)
        assert is_about(panel_width(other), 280), panel_width(other)
        # Each tab's width is its own: a reload does not read the other tab's.
        page.reload()
        other.reload()
        wait_for(lambda: is_about(panel_width(page), 480), "the first tab's width")
        wait_for(lambda: is_about(panel_width(other), 280), "the second tab's width")
    finally:
        other.close()
