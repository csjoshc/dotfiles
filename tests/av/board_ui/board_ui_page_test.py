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
