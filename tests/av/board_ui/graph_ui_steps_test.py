"""The drawer's arrows step in the order on screen, in a real Chrome driven by agent-browser: in a
List sorted by a header (a sort the address keeps) and in the roomy Graph, whose unlinked tasks sit
in rows after the linked columns. A step is read from the store: the drawer's task after each
ArrowDown."""

import json

from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import store_state as _state
from board_ui_support import tasks as _tasks
from browser_support import wait_for


def _steps(page, first: str, count: int) -> list[str]:
    """Open `first`'s drawer by a click, press ArrowDown `count` times, and answer the drawer's task
    after each press, as ids of the elements that draw them."""
    page("click", f"#{first}")
    wait_for(lambda: _state(page, "state.drawer?.uid") is not None, "the drawer")
    shorts = {task["uid"]: task["short"] for task in _tasks()}
    seen = []
    for _ in range(count):
        was = _state(page, "state.drawer.uid")
        _js(page, "document.activeElement?.blur()")  # a press in a field is the owner's typing
        page("press", "ArrowDown")
        wait_for(lambda was=was: _state(page, "state.drawer.uid") != was, "the drawer to step")
        seen.append(shorts[_state(page, "state.drawer.uid")])
    return seen


def test_the_drawer_steps_down_a_list_sorted_by_a_header(board_at):
    page, _seed = board_at("view=list")
    page("set", "viewport", "1600", "1600")  # the List draws only the rows in view
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") == len(_tasks()), "every row")
    _js(page, "[...document.querySelectorAll('#list-table th button')].find((b) => b.textContent.startsWith('Title')).click()")
    wait_for(lambda: _js(page, "document.querySelector('#list-table th[aria-sort]')?.textContent.startsWith('Title')"), "the title sort")
    # The sort is the store's, so the address keeps it for a reload or a link.
    wait_for(lambda: "sort=title" in _js(page, "location.hash"), "the sort in the address")
    rows = _js(page, "[...document.querySelectorAll('.list-row')].map((el) => el.id.slice(4))")
    assert _steps(page, f"row-{rows[0]}", 5) == rows[1:6]


def test_the_drawer_steps_through_the_roomy_graph_in_tab_order(board_at):
    page, _seed = board_at("view=graph")
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _in_page(page, "graph-loose-head"), "the unlinked rows")
    nodes = _js(page, "[...document.querySelectorAll('.graph-node')].map((el) => el.id.slice(5))")
    # From the last linked node into the first unlinked row, and along it.
    head = _js(page, "document.getElementById('graph-loose-head').getBoundingClientRect().top")
    linked = _js(page, f"[...document.querySelectorAll('.graph-node')].filter((el) => el.getBoundingClientRect().top < {json.dumps(head)}).length")
    start = linked - 2
    assert _steps(page, f"node-{nodes[start]}", 4) == nodes[start + 1 : start + 5]
