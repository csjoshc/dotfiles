"""The List and Graph views in a real Chrome driven by agent-browser: the List's virtualised table
of every filtered task, and the Graph's layered nodes with one edge per dependency, both under the
shared filter and selection. Written to hold on the stubs and on the finished components alike: a
view opens through the address, and the store's own state says what a press did.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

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


def test_the_list_is_virtualised(board_at):
    page, _seed = board_at("view=list", tasks=1000)
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    rows = "[...document.querySelectorAll('[id^=\"row-\"]')]"
    wait_for(lambda: _js(page, f"{rows}.length") > 0, "the first rows to draw")
    assert _js(page, f"{rows}.length") < 100
    last = _ordered(_tasks())[-1]
    wait_for(lambda: _at_end(page, f"row-{last['short']}"), "the last task's row at the end")
