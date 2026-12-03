"""The List and the Graph at a desktop's 1280x800 on the seeded board: the List fits the window, its
title cut to one line with the whole on hover, ids without the repo's prefix while one repo is
shown, rows by workflow, and a waiting row naming its first blocker and a count; the Graph leaves
the done tasks out until "Show done", folds them into a count on the task that needs them, opens a
graph too big for the window at full size with its columns top-aligned and the view at its top,
fitted only when asked, and one that nearly fits fitted."""

import json

from board_ui_support import (
    dispatch as _dispatch,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for

LONG = "A title much longer than any column of the table can hold, " * 4


def _list(board_at, **seed):
    page, seeded = board_at("view=list", **seed)
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") > 0, "the rows")
    return page, seeded


def _cell(page, row: str, column: int) -> dict:
    return _js(
        page,
        f"((td) => td && {{ text: td.innerText, title: td.getAttribute('title'),"
        " right: td.getBoundingClientRect().right, inner: td.scrollWidth, outer: td.clientWidth })"
        f"(document.querySelector('#row-' + {json.dumps(row)} + ' td:nth-child({column})'))",
    )


def test_the_list_fits_the_window_and_cuts_a_long_title_to_one_line(board_at):
    page, _seed = _list(board_at)
    task = next(view for view in _tasks() if view["column"] == "todo")
    _dispatch(page, {"type": "task", "payload": {"task": {**task, "title": LONG}}})
    wait_for(lambda: (_cell(page, task["short"], 3) or {}).get("title") == LONG, "the long title")
    cell = _cell(page, task["short"], 3)
    # One line, cut: the text is wider than the cell that shows it, and the cell stays in the view.
    assert cell["inner"] > cell["outer"], cell
    view = "document.querySelector('.list-view')"
    assert _js(page, f"{view}.scrollWidth <= {view}.clientWidth + 1")
    assert cell["right"] <= _js(page, f"{view}.getBoundingClientRect().right") + 1
    assert _js(page, "document.querySelector('.list-title').getBoundingClientRect().height") < 40
    # The title's column is the widest: it takes what the others leave.
    widths = _js(page, "[...document.querySelectorAll('#list-table th')].map((th) => th.offsetWidth)")
    assert widths[2] == max(widths), widths
def _graph(board_at, fragment="view=graph", **seed):
    page, seeded = board_at(fragment, **seed)
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.graph-node').length") > 0, "the nodes")
    return page, seeded


def _nodes(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('.graph-node')].map((el) => el.id)")
def _rect(page, selector: str) -> dict:
    return _js(
        page,
        f"((b) => b && {{ left: b.left, right: b.right, top: b.top, bottom: b.bottom }})"
        f"(document.querySelector({json.dumps(selector)})?.getBoundingClientRect())",
    )


def _scale(page) -> float:
    return _js(page, "new DOMMatrix(getComputedStyle(document.querySelector('.graph-plane')).transform).a")
