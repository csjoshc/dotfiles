"""Normal use and picking in a real Chrome: which real click or drag is the page's own, and which is
a comment. Every test names with `# browser reason:` the assertion a component or route test cannot make."""

import json

import fixture_upstream
import pytest
from avlib import deliver, registry, threads
from browser_support import (
    BELOW,
    ROW,
    WIDTH,
    api_show,
    at,
    html_page,
    line,
    placed,
    shows,
    wait_for,
)
from fixture_upstream import Answer
from page_support import (
    APRIL,
    MARCH,
    about,
    add_comment,
    box_is_open,
    click_at,
    comment_mode,
    drafts,
    passage_on,
    pick,
    picking,
    select_row_again,
    send_drafts,
    stays_closed,
)
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


PRESSES = 1  # the row of the page below that says how often its button was pressed


def counted_button() -> tuple[str, ...]:
    """The blocks of a test page with a button on its first row, and below it how often the button was pressed."""
    button = f'<button {placed(0)} onclick="state.textContent = `Pressed ${{++presses}} times`">Press</button>'
    return button, *shows(PRESSES, 'let presses = 0\nstate.textContent = "Not pressed"')


@pytest.fixture()
def press_page(opened):
    """An open HTML page with a button, and below it how often the button was pressed."""
    return opened(*counted_button())


def test_an_html_page_opens_in_normal_use_and_esc_leaves_picking(show, page, tmp_path):
    # browser reason: a real click presses the page's own button, and a real Esc in the page leaves picking
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(html_page(*counted_button()))
    page.goto(show(site / "report.html"))
    # As it opens the page is the user's to use: a click presses its button and opens no comment box.
    assert not picking(page)
    wait_for(lambda: passage_on(page, PRESSES) == "Not pressed", "the page to report a selection")
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"

    # In comment mode a click points at the button: the box opens for it, and the page's own handler hears nothing.
    comment_mode(page)
    click_at(page, at(0, 20))
    add_comment(page, "rename this")
    assert '"Press"' in drafts(page)[0]
    assert passage_on(page, PRESSES) == "Pressed 1 times"

    # Esc, pressed where the user is after a click: in the comment box. It leaves picking as it does in
    # the page, and discards nothing: the box stays with what it is about.
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.keyboard.press("Escape")
    assert wait_for(lambda: not picking(page), "Esc in the shell to leave picking")
    assert box_is_open(page)
    page.locator("#av-comment .av-cancel").click()
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 2 times"

    # A reload of the shell opens the page in normal use again. Esc pressed in the page itself, which a click
    # on nothing gives the keyboard to, leaves picking as well.
    page.reload()
    wait_for(lambda: passage_on(page, PRESSES) == "Not pressed", "the page to report a selection")
    assert not picking(page)
    comment_mode(page)
    pick(page, at(0, 20))
    page.locator("#av-comment .av-cancel").click()
    assert passage_on(page, PRESSES) == "Not pressed"
    click_at(page, at(BELOW, 1))
    page.keyboard.press("Escape")
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"


def test_c_toggles_picking_and_a_c_typed_in_a_field_does_not(page, opened):
    # browser reason: real key presses go to whichever of the page's field or the shell's boxes holds the focus
    field = f'<input {placed(0)} aria-label="Field">'
    button = f'<button {placed(2)} onclick="state.textContent = `Pressed ${{++presses}} times`">Press</button>'
    opened(field, *shows(PRESSES, 'let presses = 0\nstate.textContent = "Not pressed"'), button)
    assert wait_for(lambda: passage_on(page, PRESSES), "the page to report a selection") == "Not pressed"

    # Esc in the page leaves picking, and c there enters it again and leaves it: a click between is the page's.
    click_at(page, at(BELOW, 1))
    page.keyboard.press("Escape")
    assert wait_for(lambda: not picking(page), "the toggle to leave picking")
    page.keyboard.press("c")
    assert wait_for(lambda: picking(page), "the toggle to enter picking")
    page.keyboard.press("c")
    assert wait_for(lambda: not picking(page), "the toggle to leave picking again")
    click_at(page, at(2, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"

    # A c typed into the page's field is a letter, not the key: picking stays off.
    click_at(page, at(0, 100))
    page.keyboard.press("c")
    assert not wait_for(lambda: picking(page), "picking to start while typing", seconds=1, fail=False)

    # In the shell the key works the same: a click on the panel gives it the keyboard, a c in the
    # message box is a letter.
    page.locator("#av-status").click()
    page.keyboard.press("c")
    assert wait_for(lambda: picking(page), "picking to start from the shell")
    page.keyboard.press("c")
    assert wait_for(lambda: not picking(page), "picking to leave from the shell")
    page.locator("#av-input").click()
    page.keyboard.press("c")
    assert not wait_for(lambda: picking(page), "picking to start in the message box", seconds=1, fail=False)


def test_esc_pressed_in_the_page_leaves_picking_and_keeps_an_open_comment_box(page, press_page):
    # browser reason: a real Esc typed in the frame reaches the shell as a message
    assert wait_for(lambda: passage_on(page, PRESSES), "the page to report a selection") == "Not pressed"
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.locator("#av-comment textarea").press_sequentially("rename this")
    escaped = 'if (event.data?.type === "escape") window.escaped += 1'
    page.evaluate(f'window.escaped = 0; window.addEventListener("message", (event) => {{ {escaped} }})')

    # Esc pressed in the page itself, which a click on nothing gives the keyboard to.
    click_at(page, at(BELOW, 1))
    page.keyboard.press("Escape")
    wait_for(lambda: page.evaluate("window.escaped") == 1, "the page to tell the shell of the Esc")
    assert box_is_open(page)
    assert page.locator("#av-comment textarea").input_value() == "rename this"
    assert about(page) == "Press"

    # Picking is left: the next click presses the button. The page shows the count once the box is closed.
    click_at(page, at(0, 20))
    page.locator("#av-comment .av-cancel").click()
    assert passage_on(page, PRESSES) == "Pressed 1 times"


def test_the_comment_toggle_turns_picking_back_on_for_an_html_file(page, press_page):
    # browser reason: the toggle's state decides whether a real click presses the page
    assert wait_for(lambda: passage_on(page, PRESSES), "the page to report a selection") == "Not pressed"
    assert picking(page)
    page.keyboard.press("Escape")
    assert not picking(page)
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"

    page.locator("#av-pick").click()
    assert picking(page)
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "Press"
    page.locator("#av-comment .av-cancel").click()
    assert passage_on(page, PRESSES) == "Pressed 1 times"


def test_box_at_selection_rect(page, opened):
    # browser reason: the painted comment box against a real selection's rectangle in a framed page
    opened(line(0, "Sales by month"), line(1, "March"))
    assert wait_for(lambda: passage_on(page, 1), "the page to report a selection") == "March"
    select_row_again(page, 0)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    box = page.locator("#av-comment").bounding_box()
    # The selection is the first row of the frame: its left edge is the frame's, under the header. The
    # box opens there, just under it, and not at the frame's corner by the panel.
    assert box["x"] == pytest.approx(0, abs=2)
    assert 44 <= box["y"] <= 44 + ROW + 20


def test_exit_after_send_one_esc_meaning(page, opened):
    # browser reason: a real Send and real Esc presses, in the shell and in the frame
    opened(line(0, "Sales by month"), line(1, "March"))

    # Send now: the comment goes, and picking leaves with it.
    select_row_again(page, 0)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.locator("#av-comment textarea").fill("rename this")
    page.locator("#av-comment .av-now").click()
    wait_for(lambda: not box_is_open(page), "the box to close once the server took the comment")
    assert not picking(page)

    # Esc means one thing: it leaves picking and discards nothing. In the shell, where the box has the keyboard...
    comment_mode(page)
    select_row_again(page, 1)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.keyboard.press("Escape")
    assert wait_for(lambda: not picking(page), "Esc in the shell to leave picking")
    assert box_is_open(page), "a comment is not discarded"
    page.locator("#av-comment .av-cancel").click()

    # ...and in the frame, which the shell hears of as a message.
    comment_mode(page)
    select_row_again(page, 1)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    click_at(page, at(BELOW, 1))  # gives the keyboard to the frame: the shell hears no click of it
    page.keyboard.press("Escape")
    assert wait_for(lambda: not picking(page), "Esc in the frame to leave picking")
    assert box_is_open(page), "a comment is not discarded"


HTML = ("Content-Type", "text/html; charset=utf-8")


@pytest.fixture()
def app(av_server, page, tmp_path):
    """app(pages, **session) runs an app for the test, opens its first page as `av page <url>` does, and returns
    the key of the thread its comments are filed in. `pages` gives the blocks of the test page the app serves at
    each path. The app is the fixture upstream, in this process; the av server in front of it is the test's own."""
    with fixture_upstream.Upstream() as upstream:

        def serve_and_open(pages, **session):
            for path, blocks in pages.items():
                upstream.answers[path] = Answer(headers=[HTML], body=html_page(*blocks).encode())
            project = tmp_path / "project"
            project.mkdir()
            page.goto(api_show(url=upstream.origin, project=str(project), **session))
            # The one page this test opened: its row names its thread.
            [row] = registry.load_pages().values()
            return deliver.thread_key(row)

        yield serve_and_open


@pytest.fixture()
def press_app(app, page):
    """An open app with a button, and below it how often the button was pressed: the app's own counter."""
    app({"/": counted_button()})
    assert wait_for(lambda: passage_on(page, PRESSES), "the app to report a selection") == "Not pressed"


def test_an_app_opens_in_normal_use_and_a_click_reaches_it(page, press_app):
    # browser reason: a real click reaches the app that served the frame
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"
    assert not picking(page)


def test_with_the_comment_toggle_on_a_click_points_at_an_element(page, press_app):
    # browser reason: with picking on, the same real click is not heard by the app's own handler
    page.locator("#av-pick").click()
    assert picking(page)
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "Press"
    # The click was made to point: the app's own handler heard nothing.
    page.locator("#av-comment .av-cancel").click()
    assert passage_on(page, PRESSES) == "Not pressed"


def test_esc_turns_the_comment_toggle_off(page, press_app):
    # browser reason: a real Esc pressed in the app itself reaches the shell
    # Esc pressed in the shell, where the keyboard is once the toggle was pressed.
    page.locator("#av-pick").click()
    assert picking(page)
    page.keyboard.press("Escape")
    assert not picking(page)
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 1 times"

    # Esc pressed in the app itself, which a click on its background gives the keyboard to: the shell hears of
    # it from the frame.
    escaped = 'if (event.data?.type === "escape") window.escaped += 1'
    page.evaluate(f'window.escaped = 0; window.addEventListener("message", (event) => {{ {escaped} }})')
    page.locator("#av-pick").click()
    assert picking(page)
    click_at(page, at(BELOW, 1))
    page.keyboard.press("Escape")
    wait_for(lambda: page.evaluate("window.escaped") == 1, "the app to tell the shell of the Esc")
    assert not picking(page)
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, PRESSES) == "Pressed 2 times"


# What a page can say with no one pointing at anything: the two reports of a bridge, well-formed, about a
# button the page chose.
SAID_OF_A_CLICK = {
    "type": "picked",
    "target": {"selector": "#deploy", "tag": "button", "text": "Deploy to production"},
    "description": {"role": "button", "name": "", "path": "main > button#deploy", "heading": "", "inside": ""},
    "route": "/",
}


SAID_OF_A_SELECTION = {
    "type": "selected",
    "passage": {"exact": "Deploy to production", "prefix": "", "suffix": ""},
    "route": "/",
}


def field_that_tells(message: dict) -> tuple[str, str]:
    """The blocks of an app page with a text field on its first row. When the field takes the caret, the page
    posts `message` to its shell: a report made at the moment the user starts to type in the app."""
    tells = f"<script>function tell() {{ parent.postMessage({json.dumps(message)}, '*') }}</script>"
    return f'<input {placed(0)} onfocus="tell()">', tells


def told(page, kind: str):
    """Start counting the messages of one type that reach the shell's window; told() is how many have."""
    counts = f'if (event.data?.type === "{kind}") window.told += 1'
    page.evaluate(f'window.told = 0; window.addEventListener("message", (event) => {{ {counts} }})')
    return lambda: page.evaluate("window.told")


def test_in_normal_use_a_click_the_page_reports_by_itself_opens_no_comment_box(page, app):
    # browser reason: a page's own report of a click is not a click
    # The bridge reports a click only while the Comment toggle is on. With it off, such a report is the
    # page's own, about an element no one clicked.
    app({"/": (*field_that_tells(SAID_OF_A_CLICK), line(1, "Name"))})
    assert wait_for(lambda: passage_on(page, 1), "the app to report a selection") == "Name"
    assert not picking(page)
    arrived = told(page, "picked")
    click_at(page, at(0, 20))
    wait_for(lambda: arrived() == 1, "the page's report to arrive")
    assert stays_closed(page)


def test_in_normal_use_a_selection_the_page_reports_opens_no_box_and_keys_file_nothing(page, app):
    # browser reason: real keystrokes stay with the app's field after its own report of a selection
    # A selection is a comment only while the Comment toggle is on. With it off a page that says one was made
    # opens nothing, and the keyboard stays with the app the user is typing in.
    keys = shows(2, 'document.querySelector("input").onkeydown = event => { state.textContent += event.key }')
    subject = app({"/": (*field_that_tells(SAID_OF_A_SELECTION), line(1, "Name"), *keys)})
    assert wait_for(lambda: passage_on(page, 1), "the app to report a selection") == "Name"
    assert not picking(page)
    arrived = told(page, "selected")
    click_at(page, at(0, 20))
    wait_for(lambda: arrived() == 1, "the page's report to arrive")
    assert stays_closed(page)
    # What the user goes on to type is the app's: no key presses a button of the shell.
    page.keyboard.type("ada")
    expect(page.frame_locator(".av-frame").locator("#state")).to_have_text("ada")
    for key in ("Tab", "Tab", "Enter"):
        page.keyboard.press(key)
    assert wait_for(lambda: threads.Thread(subject).requests, "a request", seconds=1.5, fail=False) is None
    assert drafts(page) == []


def test_a_selection_made_in_normal_use_opens_no_comment_box(page, report_page):
    # browser reason: a real drag made to read text opens nothing, and c turns the next one into a comment
    # Text selected to read or to copy is the user's own: only `c` or the toggle makes a selection a comment.
    assert wait_for(lambda: passage_on(page, MARCH), "the page to report a selection") == "March"
    comment_mode(page, False)
    select_row_again(page, MARCH)
    assert stays_closed(page)
    page.keyboard.press("c")
    assert wait_for(lambda: picking(page), "c to turn comment mode on")
    select_row_again(page, APRIL)
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "April"


def test_a_click_made_to_point_is_not_heard_by_the_page_as_a_press_either(page, opened):
    # browser reason: the page hears no pointerdown or mousedown from a real press made to point
    # A menu or a drag handle acts on the press, before there is a click: while picking it hears neither the
    # press nor its release.
    handlers = " ".join(f'on{kind}="heard(event)"' for kind in ("pointerdown", "mousedown", "pointerup", "mouseup"))
    hears = """const types = []
      function heard(event) { types.push(event.type); state.textContent = types.join(" ") }
      state.textContent = "Nothing heard"
    """
    opened(f"<button {placed(0)} {handlers}>Menu</button>", *shows(1, hears))
    assert wait_for(lambda: passage_on(page, 1), "the page to report a selection") == "Nothing heard"
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "Menu"
    page.locator("#av-comment .av-cancel").click()
    assert passage_on(page, 1) == "Nothing heard"
    # In normal use the same click is the page's own, its press and its release included.
    page.keyboard.press("Escape")
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert passage_on(page, 1) == "pointerdown mousedown pointerup mouseup"


# Where the app below goes without loading a page: a path, a query and a fragment.
MOVED = "/settings?tab=2#billing"


def test_a_comment_made_after_a_client_side_navigation_carries_the_new_route(page, app):
    # browser reason: history.pushState inside the frame changes the route the shell files
    button = f"""<button {placed(0)} onclick="history.pushState(null, '', '{MOVED}')">Settings</button>"""
    subject = app({"/": (button, line(1, "Billing address"))})
    assert wait_for(lambda: passage_on(page, 1), "the app to report a selection") == "Billing address"
    click_at(page, at(0, 20))
    comment_mode(page)
    select_row_again(page, 1)
    add_comment(page, "rename it")
    [filed] = send_drafts(page, subject)
    assert (filed.kind, filed.args["selection"], filed.args.get("route")) == ("comment", "Billing address", MOVED)


def test_comments_on_two_routes_reach_the_session_as_one_message_with_their_routes(page, app, inbox):
    # browser reason: a real link click loads the app's second page in the frame
    session, received = inbox
    first = (f'<a {placed(0)} href="/orders?year=2026">Orders</a>', line(1, "Shipping address"))
    second = (f'<button {placed(0)} id="export">Export</button>', line(1, "Orders of 2026"))
    subject = app({"/": first, "/orders": second}, **session)
    assert wait_for(lambda: passage_on(page, 1), "the app to report a selection") == "Shipping address"
    comment_mode(page)
    select_row_again(page, 1)
    add_comment(page, "say which one")
    # The link is followed in normal use: the app loads its second page in the frame.
    comment_mode(page, False)
    click_at(page, at(0, 20))
    wait_for(lambda: passage_on(page, 1) == "Orders of 2026", "the app to show its orders")
    page.locator("#av-pick").click()
    click_at(page, at(0, 20))
    add_comment(page, "name the file")
    assert len(drafts(page)) == 2

    passage, button = send_drafts(page, subject)
    assert (passage.kind, passage.text, passage.args["selection"]) == ("comment", "say which one", "Shipping address")
    assert (button.kind, button.text, button.args["selector"]) == ("element", "name the file", "#export")
    [message] = received()
    assert [found for found in message.splitlines() if found.startswith("Request ")] == [
        f'Request {passage.id}: a passage at "/"',
        f'Request {button.id}: an element at "/orders?year=2026"',
    ]


def test_the_comment_toggle_stays_on_when_the_app_loads_a_new_page(page, app):
    # browser reason: a real key press navigates the app and picking survives it
    # The app goes to its next page when N is pressed in it: a click made to point presses nothing of the app's.
    on_n = (
        '<script>addEventListener("keydown", (event) => { if (event.key === "n") location.assign("/next") })</script>'
    )
    app({"/": (line(1, "First page"), on_n), "/next": (f"<button {placed(0)}>Archive</button>", line(1, "Next page"))})
    assert wait_for(lambda: passage_on(page, 1), "the app to report a selection") == "First page"
    page.locator("#av-pick").click()
    # A click on the app's background gives the app the keyboard.
    click_at(page, at(BELOW, 1))
    page.keyboard.press("n")
    wait_for(lambda: passage_on(page, 1) == "Next page", "the app to load its next page")
    assert picking(page)
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "Archive"


def test_pick_promotes_to_interactive_ancestor(page, opened):
    # browser reason: a real click on a span inside a button promotes to the button
    report = opened(f'<button {placed(0)} id="save"><span>Save changes</span></button>')
    pick(page, at(0, 20))
    add_comment(page, "rename this")
    [filed] = send_drafts(page, deliver.canonical(str(report)))
    # The pick names the control the span is in, with where it is and the markup that drew it.
    assert (filed.kind, filed.args["selector"], filed.args["tag"]) == ("element", "#save", "button")
    assert filed.args["text"] == "Save changes"
    assert filed.args["geometry"].startswith(f"{WIDTH}x{ROW} at ")
    assert filed.args["snippet"].startswith("<button") and 'id="save"' in filed.args["snippet"]


def test_pick_in_shadow_dom(page, opened):
    # browser reason: a real click inside a shadow tree resolves to the host the document holds
    widget = """<div id="widget" style="position:absolute;left:0;top:0;width:600px;height:40px"></div>
      <script>
        const root = document.getElementById("widget").attachShadow({ mode: "open" })
        root.innerHTML = '<button style="width:100%;height:100%">Save changes</button>'
      </script>"""
    report = opened(widget)
    pick(page, at(0, 20))
    add_comment(page, "rename this")
    [filed] = send_drafts(page, deliver.canonical(str(report)))
    # composedPath finds the host: the button is in the shadow tree, which no document selector sees.
    assert (filed.args["selector"], filed.args["tag"]) == ("#widget", "div")
    assert "<button" not in filed.args["snippet"]


def test_pick_canvas_at_375px(page, opened):
    # browser reason: a real click on a canvas sends the point in it, with the frame 375px wide
    style = "position:absolute;left:0;top:0;width:375px;height:40px;margin:0;padding:0;border:0"
    canvas = '<canvas width="375" height="40" style="display:block;width:375px;height:40px"></canvas>'
    report = opened(f'<button id="chart-button" style="{style}">{canvas}</button>')
    # The frame of the page is 375px wide, as a narrow window lays it out.
    page.evaluate('document.querySelector(".av-frame").style.flex = "0 0 375px"')
    pick(page, at(0, 100))
    add_comment(page, "fix the chart")
    [filed] = send_drafts(page, deliver.canonical(str(report)))
    # The click promotes to the button around the canvas, and the point in the canvas comes with it.
    assert (filed.args["selector"], filed.args["tag"]) == ("#chart-button", "button")
    assert "click 100,20" in filed.args["geometry"]
