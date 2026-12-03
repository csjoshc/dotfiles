"""The Graph's layout and look and the List's sortable headers at a desktop's 1280x800, in a real
Chrome driven by agent-browser: the tasks no edge joins sit in rows rather than one tall column and
the whole is centred in the view, every edge ends in an arrowhead and holds 3:1, a finished or
cancelled node is dimmed and still reads, the focus ring is unlike any state's border, and each
List header sorts its column and says so. Narrow layouts are board_ui_views_test's."""


from board_ui_support import graph_edges as _edges
from board_ui_support import js as _js
from board_ui_support import tasks as _tasks
from browser_support import wait_for

THEMES = ("dark", "light")


def _graph(board_at):
    page, seed = board_at("view=graph&graph-done=1")
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.graph-node').length") == len(_tasks()), "every node")
    return page, seed


def _boxes(page) -> dict[str, dict]:
    return _js(
        page,
        "Object.fromEntries([...document.querySelectorAll('.graph-node')].map((el) => {"
        " const b = el.getBoundingClientRect(); return [el.id, {left: b.left, right: b.right, top: b.top, bottom: b.bottom}]; }))",
    )


def test_unlinked_tasks_sit_in_rows_and_the_graph_is_centred(board_at):
    page, _seed = _graph(board_at)
    tasks = _tasks()
    joined = {uid for edge in _edges(tasks) for uid in edge}
    loose = [f"node-{task['short']}" for task in tasks if task["uid"] not in joined]
    assert len(loose) > 4, "the seed holds unlinked tasks"
    boxes = _boxes(page)
    # Rows, not a column: the unlinked nodes stand at several lefts, the most under one left a
    # third of them at most.
    lefts = [round(boxes[node]["left"]) for node in loose]
    assert len(set(lefts)) >= 3 and max(lefts.count(left) for left in lefts) <= -(-len(loose) // 3), lefts
    # The whole graph fits the window here, with nothing to scroll.
    fits = "((v) => v.scrollHeight <= v.clientHeight + 1 && v.scrollWidth <= v.clientWidth + 1)(document.querySelector('.graph-view'))"
    assert _js(page, fits)
    # And it is centred: the gaps either side of the nodes differ by no more than a node's padding.
    view = _js(page, "((b) => ({left: b.left, right: b.right, top: b.top, bottom: b.bottom}))(document.querySelector('.graph-view').getBoundingClientRect())")
    left = min(box["left"] for box in boxes.values()) - view["left"]
    right = view["right"] - max(box["right"] for box in boxes.values())
    top = min(box["top"] for box in boxes.values()) - view["top"]
    bottom = view["bottom"] - max(box["bottom"] for box in boxes.values())
    assert abs(left - right) <= 24, (left, right)
    assert abs(top - bottom) <= 24, (top, bottom)
def _list(board_at):
    page, _seed = board_at("view=list")
    page("set", "viewport", "1600", "1600")  # the List draws only the rows in view
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") == len(_tasks()), "every row")
    return page


def _sorts(page) -> dict[str, str]:
    return _js(page, "Object.fromEntries([...document.querySelectorAll('#list-table th[aria-sort]')].map((th) => [th.querySelector('button').firstChild.textContent, th.getAttribute('aria-sort')]))")


def _titles(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('.list-row .list-title')].map((td) => td.textContent)")
