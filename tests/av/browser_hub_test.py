"""The hub's link to a project's board, in a real Chrome driven by agent-browser."""

import re
from datetime import UTC, datetime
from html import escape

import pytest
from avlib import board
from browser_support import (
    AGENT_BROWSER,
    ASKED,
    RELEASED,
    ask_button,
    at,
    click_at,
    comment_mode,
    html_page,
    line,
    passage_on,
    placed,
    wait_for,
)

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def test_the_hub_link_opens_the_repos_board(bd, show, page, tmp_path):
    # red-first: exempt preservation; unchanged link and press, now on a finding's release instead of Start.
    # The board of a project, registered as `av board` leaves it, and the hub's own link to it on the first
    # row of a page at the hub's path: the test knows where that row is, and cannot read inside a frame.
    path = board.page_path(tmp_path / "proj")
    path.parent.mkdir(parents=True)
    path.write_text(html_page(*ask_button()))
    board_url = show(path)
    hub = board.hub([{"project": tmp_path / "proj", "url": board_url, "data": None}], datetime.now(UTC))
    link = re.search(r"<a [^>]*>.*?</a>", hub)
    assert link and escape(board_url) in link[0]
    board.hub_path().parent.mkdir(parents=True)
    board.hub_path().write_text(html_page(f"<div {placed(0)}>{link[0]}</div>", line(1, "Boards")))
    hub_url = show(board.hub_path())
    # The board's own link back, on the page's third row, as refresh draws it while the hub is among
    # av's pages. The file is read again on each load: its address stays the one given above.
    data = board.shape("", "[]")
    data["findings"] = []
    board_html = board.page(data, "proj", hub=hub_url)
    back = re.search(re.escape(f'<a class="orch-run" href="{escape(hub_url)}">') + r".*?Boards</a>", board_html, re.DOTALL)
    assert back
    # The icon's own rule, so it stays its 16 pixels: a test page carries none of the board's styles.
    path.write_text(html_page(*ask_button(), "<style>.orch-icon { width: 16px; height: 16px }</style>", f"<div {placed(3)}>{back[0]}</div>"))
    page("open", hub_url)
    wait_for(lambda: passage_on(page, 1) == "Boards", "the hub to report a selection")
    assert len(page("tab", "list")["tabs"]) == 1
    click_at(page, at(0, 20))
    # The link names a page of av's, so a click is the shell's to follow itself: the tab is the
    # board's now — a frame may not move the page around it — and no second tab opens.
    wait_for(lambda: page("get", "url")["url"] == board_url, "the tab to become the board")
    assert len(page("tab", "list")["tabs"]) == 1
    # There the board is a page of av like any other: its bridge reports a selection, and its button runs its step.
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the board to report a selection")
    comment_mode(page, False)
    click_at(page, at(0, 20))
    wait_for(bd.calls, "the bd call to run")
    assert bd.calls() == [(str((tmp_path / "proj").resolve()), RELEASED)]
    # And its Boards link walks the same way back: the one tab, on the hub's own page again.
    click_at(page, at(3, 20))
    wait_for(lambda: page("get", "url")["url"] == hub_url, "the tab to become the hub again")
    assert len(page("tab", "list")["tabs"]) == 1
    wait_for(lambda: passage_on(page, 1) == "Boards", "the hub to report a selection again")
