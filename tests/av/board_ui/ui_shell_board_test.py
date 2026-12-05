"""The board in the shell's one header, at a desktop's 1280 px: the board's tools in the header's page
zone and its text size in the cluster, beside the shell's one theme switch, help and panel toggle; one
row, with the secondary tools folded into More before New task would wrap; no gutter where the folded
panel was; and grouping off in the graph. The seeded board and the page come from this directory's
conftest; agent-browser and the runtime's packages or the file skips."""

import json

import pytest
from board_ui_support import js as _js
from browser_support import wait_for
from ui_shell_shots import start

# The cluster, the same on every page, in its order.
CLUSTER = ["av-theme", "av-help", "zoom-out", "zoom-reset", "zoom-in", "av-fold"]
# Every control of the header's row: its top and bottom, and whether it is drawn.
ROW = """[...document.querySelectorAll("#av-bar button")].filter((b) => b.checkVisibility())
  .map((b) => { const r = b.getBoundingClientRect(); return [b.id, Math.round(r.top), Math.round(r.bottom)] })"""


@pytest.fixture()
def seeded(read_only_seeded):
    """The module's board: these tests only read it, so one build serves them all."""
    return read_only_seeded


def _ids(page, selector: str) -> list:
    return _js(page, f"[...document.querySelectorAll({json.dumps(selector)})].filter((b) => b.checkVisibility()).map((b) => b.id)")


def _drawn(page) -> bool:
    return _js(page, "!!document.querySelector('#av-tools #app-header #header-new-task')")


def _one_row(page) -> list:
    """The controls of the header that stand off its first row."""
    row = _js(page, ROW)
    top = min(t for _, t, _ in row)
    first = max(b for _, t, b in row if t == top)
    return [name for name, t, _ in row if t >= first]


def test_the_board_tools_stand_in_the_shells_one_header(board_at):
    page, _ = board_at()
    shot = start(page, "board-header")
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    # One header: the board draws no bar of its own, and there is one theme switch on the page.
    assert _js(page, "document.querySelectorAll('header').length") == 1
    assert _js(page, "document.querySelectorAll('#av-theme, #header-theme').length") == 1
    assert _js(page, "document.querySelector('#av-kind').textContent") == "Board"
    # The cluster on the right, the board's text size in it.
    assert _ids(page, "#av-cluster button") == CLUSTER
    assert _ids(page, "#av-tools button")[:3] == ["view-switch-board", "view-switch-list", "view-switch-graph"]
    # One row at 1280 px: a tool folds into More rather than the row wrapping.
    assert _one_row(page) == []
    shot("board")
    # Nothing folds away while the row fits, as it does at a wider window whatever font the platform's
    # browser picks: at 1280 its labels are wider than macOS's, so that width alone proves no such thing.
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _ids(page, "#header-more") == [], "the row to unfold")
    assert _one_row(page) == []


def test_the_secondary_tools_fold_into_more_before_new_task_wraps(board_at):
    page, _ = board_at()
    shot = start(page, "board-header-150")
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    for _ in range(5):
        page("click", "#zoom-in")
    wait_for(lambda: _js(page, "document.querySelector('#zoom-reset').textContent") == "150%", "the text at 150%")
    wait_for(lambda: _ids(page, "#header-more") == ["header-more"], "the secondary tools to fold into More")
    assert _one_row(page) == []
    assert _ids(page, "#header-notify") == []
    # Nothing of the row is cut at the zone's edge: New task is whole, left of the cluster.
    new, cluster = _js(page, "['#header-new-task', '#av-cluster'].map((s) => document.querySelector(s).getBoundingClientRect())"
                       ".map((r) => [r.left, r.right])")
    assert new[1] <= cluster[0]
    shot("folded")
    page("click", "#header-more")
    wait_for(lambda: _ids(page, ".header-more #header-notify") == ["header-notify"], "Alerts in the More popover")
    page("press", "Escape")
    page("click", "#zoom-reset")
    wait_for(lambda: _ids(page, "#header-more") == [], "the tools back on the row at 100%")
    page("eval", "localStorage.removeItem('av-board-zoom')")



def test_the_folded_panel_leaves_no_gutter_and_the_header_brings_it_back(board_at):
    page, _ = board_at()
    shot = start(page, "board-panel")
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    # Folded, the panel is not drawn at all: the board reaches the window's right edge.
    assert _js(page, "document.querySelector('#av-panel').checkVisibility()") is False
    assert _js(page, "Math.round(document.querySelector('#board-root').getBoundingClientRect().right)") == _js(
        page, "document.documentElement.clientWidth")
    page("click", "#av-fold")
    wait_for(lambda: _js(page, "document.querySelector('#av-panel').checkVisibility()"), "the panel to open")
    # Open, it stands under the header, never over it.
    bar, panel = _js(page, "['#av-bar', '#av-panel'].map((s) => Math.round(document.querySelector(s).getBoundingClientRect().bottom))")
    assert _js(page, "Math.round(document.querySelector('#av-panel').getBoundingClientRect().top)") == bar
    assert panel == 800
    shot("panel-open")
    page("click", "#av-fold")



def test_the_graph_takes_no_grouping(board_at):
    page, _ = board_at()
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    page("click", "#view-switch-graph")
    off = "['none', 'epic'].map((g) => document.getElementById(`group-switch-${g}`).getAttribute('aria-disabled'))"
    wait_for(lambda: _js(page, off) == ["true", "true"], "the grouping switches to be off")
    page("click", "#group-switch-epic")
    assert _js(page, "window.__board.getState().group") == "none"
    page("click", "#view-switch-board")
    wait_for(lambda: _js(page, off) == [None, None], "the grouping switches back on")



def test_the_headers_help_opens_the_boards_keys(board_at):
    page, _ = board_at()
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    page("click", "#av-help")
    wait_for(lambda: _js(page, "!!document.getElementById('help-overlay')"), "the board's help")
    page("press", "Escape")
    wait_for(lambda: not _js(page, "!!document.getElementById('help-overlay')"), "the help to close")

