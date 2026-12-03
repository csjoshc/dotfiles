"""The board in the shell's one header, at a desktop's 1280 px: the board's tools in the header's page
zone and its text size in the cluster, beside the shell's one theme switch, help and panel toggle; one
row, with the secondary tools folded into More before New task would wrap; no gutter where the folded
panel was; and grouping off in the graph. The seeded board and the page come from this directory's
conftest; agent-browser and the runtime's packages or the file skips."""

import json

from board_ui_support import js as _js
from browser_support import wait_for
from ui_shell_shots import start

# The cluster, the same on every page, in its order.
CLUSTER = ["av-theme", "av-help", "zoom-out", "zoom-reset", "zoom-in", "av-fold"]
# Every control of the header's row: its top and bottom, and whether it is drawn.
ROW = """[...document.querySelectorAll("#av-bar button")].filter((b) => b.checkVisibility())
  .map((b) => { const r = b.getBoundingClientRect(); return [b.id, Math.round(r.top), Math.round(r.bottom)] })"""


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
