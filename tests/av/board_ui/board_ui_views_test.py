"""The List and Graph views in a real Chrome driven by agent-browser: the List's virtualised table
of every filtered task, and the Graph's layered nodes with one edge per dependency, both under the
shared filter and selection. Written to hold on the stubs and on the finished components alike: a
view opens through the address, and the store's own state says what a press did.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

from board_ui_support import (
    box_or_none as _box,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    ordered_tasks as _ordered,
)
from board_ui_support import (
    rect as _rect,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


def _at_end(page, element_id: str) -> bool:
    """Send the virtualised table's scroller to its end and say whether `element_id` is drawn. A
    test polls this: until the table has measured its rows and its viewport, the end it scrolled to
    is not the end, so one scroll can leave the last row undrawn."""
    return _js(
        page,
        "((s) => { s.scrollTop = s.scrollHeight; })(document.querySelector('[data-virtuoso-scroller]'));"
        f" document.getElementById({json.dumps(element_id)}) !== null",
    )


def _nodes_out_of_view(page) -> list[str]:
    """The id of every graph node no scroll of its view can put wholly inside the window."""
    return _js(
        page,
        "(() => { const view = document.querySelector('.graph-view').getBoundingClientRect();"
        " const out = [];"
        " for (const el of document.querySelectorAll('.graph-node')) {"
        " el.scrollIntoView(); const box = el.getBoundingClientRect();"
        " if (box.left < view.left - 1 || box.right > view.right + 1 ||"
        " box.top < view.top - 1 || box.bottom > view.bottom + 1) out.push(el.id); }"
        " return out; })()",
    )


def test_the_list_is_virtualised(board_at):
    page, _seed = board_at("view=list", tasks=1000)
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    rows = "[...document.querySelectorAll('[id^=\"row-\"]')]"
    wait_for(lambda: _js(page, f"{rows}.length") > 0, "the first rows to draw")
    assert _js(page, f"{rows}.length") < 100
    last = _ordered(_tasks())[-1]
    wait_for(lambda: _at_end(page, f"row-{last['short']}"), "the last task's row at the end")
def _cut_by_the_view(page, element_id: str) -> bool:
    """Whether the view's edge cuts the element's box."""
    box, view = _rect(page, element_id), _box(page, ".graph-view")
    return (
        box["left"] < view["left"] - 1
        or box["right"] > view["right"] + 1
        or box["top"] < view["top"] - 1
        or box["bottom"] > view["bottom"] + 1
    )


def _tabbed_nodes_left_cut(page) -> list[str]:
    """Tab through the graph's nodes with real keys, from the first node on: the id of each node
    that is focused while the view's edge still cuts it."""
    first = _js(page, "document.querySelector('.graph-node')?.id")
    page("focus", f"#{first}")
    total = _js(page, "document.querySelectorAll('.graph-node').length")
    cut = []
    for _ in range(total + 1):
        now = _js(page, "document.activeElement?.id || ''")
        if not str(now).startswith("node-"):
            break
        if _cut_by_the_view(page, now):
            cut.append(now)
        page("press", "Tab")
    return cut
def _lines_not_whole(page) -> list[dict]:
    """Every line of every node — id, title, state — that does not show whole: a box shorter than
    its line height (a cut or shrunk line), a line that wrapped (its text needs more than one),
    or any line the node's own height clips."""
    return _js(
        page,
        "(() => { const out = [];"
        " for (const node of document.querySelectorAll('.graph-node')) {"
        " const clipped = node.scrollHeight > node.clientHeight + 1;"
        " for (const name of ['.graph-id', '.graph-title', '.graph-state']) {"
        " const el = node.querySelector(name);"
        " const line = parseFloat(getComputedStyle(el).lineHeight);"
        " const box = el.getBoundingClientRect().height;"
        " if (box < line - 0.5 || el.scrollHeight > line + 1 || clipped) {"
        " out.push({ id: node.id, name, box, line, needs: el.scrollHeight, clipped }); }"
        " } } return out; })()",
    )
