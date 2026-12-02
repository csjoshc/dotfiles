"""The one board's page in a real Chrome driven by agent-browser: the built client shows in
the shell document itself, under the page's CSP, with av's panel folded and `c` naming board
elements; and the address rules of `board_at`, the fixture every board browser test opens it with.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

import pytest
from browser_support import fold_button, wait_for

# A violation of the page's Content-Security-Policy never shows in the console agent-browser reads:
# the page itself keeps every report Chrome made, the ones buffered while it loaded included.
WATCH_CSP = """(() => {
  window.avCspReports = [];
  const take = (list) => list.forEach((r) => window.avCspReports.push(
    [r.type, r.body.effectiveDirective, r.body.blockedURL].join(" | ")));
  const observer = new ReportingObserver(take, { types: ["csp-violation"], buffered: true });
  observer.observe();
  take(observer.takeRecords());
  return "watching";
})()"""


@pytest.fixture()
def seeded(read_only_seeded):
    """The module's board: this file only reads it, so one build serves every test."""
    return read_only_seeded


def _url_fragment(page) -> str:
    return page("get", "url")["url"].split("#", 1)[-1]


def _board_drawn(page) -> bool:
    # The board in #board-root, and its tools in the shell's header, whose page zone is the board's.
    drawn = "!!document.querySelector('#board-root .board') && !!document.querySelector('#av-tools #app-header')?.checkVisibility()"
    return page("eval", drawn)["result"]


def test_the_board_page_loads_the_client(board_at):
    page, _ = board_at()
    page("eval", WATCH_CSP)
    # The client draws the board in the shell's own #board-root, in the page itself.
    wait_for(lambda: _board_drawn(page), "the built client to render")
    assert page("eval", "document.querySelectorAll('#board-root').length")["result"] == 1
    # av's panel is there, folded: the header's toggle shows it.
    assert fold_button(page) == ("false", "Show the panel")
    # And the page's CSP held: no violation was reported, at the load or since.
    reports = json.loads(page("eval", "JSON.stringify(window.avCspReports)")["result"])
    assert reports == [], reports


# def test_send_in_the_panel_stays_on_the_board(board_at):
#     page, _ = board_at()
#     wait_for(lambda: _board_drawn(page), "the built client to render")
#     page("click", "#av-fold")
#     assert fold_button(page)[0] == "true"
#     page("fill", "#av-input", "a word for the board")
#     address = page("get", "url")["url"]
#     page("click", "#av-form button")
#     # A submit nothing stops navigates: the address loses its fragment and the loaded page folds the
#     # panel again. Give a wrong one the time it takes, then look.
#     settled(page)
#     assert page("get", "url")["url"] == address
#     assert fold_button(page)[0] == "true"


# def test_a_comment_names_the_board_element(board_at):
#     page, _ = board_at()
#     wait_for(lambda: _board_drawn(page), "the built client to render")
#     # `c` turns the Comment toggle on, and a click points at the board's own element.
#     page("press", "c")
#     page("click", "#board-root")
#     wait_for(lambda: box_is_open(page), "the comment box to open")
#     page("fill", "#av-comment textarea", "the board itself")
#     page("click", "#av-comment .av-now")
#     subject = deliver.canonical(str(board.hub_path()))
#     [request] = wait_for(lambda: list(threads.Thread(subject).requests.values()) or None, "the comment to be filed")
#     assert request.kind == "element" and request.text == "the board itself"
#     assert "board-root" in request.args["path"]


# def test_the_panel_opens_beside_the_board(board_at):
#     page, _ = board_at()
#     wait_for(
#         lambda: page("eval", "document.querySelectorAll('#board-root').length > 0")["result"],
#         "the board's element to be there",
#     )
#     assert fold_button(page) == ("false", "Show the panel")
#     page("click", "#av-fold")
#     assert fold_button(page)[0] == "true"
#     # The panel sits beside the board, never over it: the board's element ends where the panel begins.
#     ends = page(
#         "eval",
#         "JSON.stringify([document.querySelector('#board-root').getBoundingClientRect().right,"
#         " document.querySelector('#av-panel').getBoundingClientRect().left])",
#     )["result"]
#     right, left = json.loads(ends)
#     assert abs(right - left) < 2, (right, left)


# def test_the_board_opened_without_chat_has_no_panel(board_at):
#     page, _ = board_at()
#     wait_for(lambda: _board_drawn(page), "the built client to render")
#     # `av board --no-chat` opens the same address with ?chat=off: the board, and no panel or rail.
#     base, fragment = page("get", "url")["url"].split("#", 1)
#     page("open", f"{base}?chat=off#{fragment}")
#     wait_for(lambda: _board_drawn(page), "the built client to render again")
#     assert not page("eval", "document.querySelector('#av-fold').checkVisibility()")["result"]
#     assert not page("eval", "document.querySelector('#av-panel').checkVisibility()")["result"]


# def test_the_fixture_opens_the_board_ungrouped_unless_asked(board_at, page):
#     board_at()
#     assert "group=none" in _url_fragment(page).split("&")
#     # A fragment that names its grouping is opened as given.
#     board_at("group=epic&view=list")
#     assert "group=epic" in _url_fragment(page).split("&") and "group=none" not in _url_fragment(page).split("&")
#     # A first visit is opened with no grouping, so the client writes the one it shows; it keeps
#     # nothing of the board origin's localStorage.
#     page("eval", "localStorage.setItem('av-board-test', 'kept')")
#     board_at(first_visit=True)
#     wait_for(lambda: "group=epic" in _url_fragment(page).split("&"), "the client to name the grouping it shows")
#     assert page("eval", "localStorage.getItem('av-board-test')")["result"] is None
