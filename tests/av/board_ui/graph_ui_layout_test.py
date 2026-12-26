"""The Graph's layout and look and the List's sortable headers at a desktop's 1280x800, in a real
Chrome driven by agent-browser: the tasks no edge joins sit in rows rather than one tall column and
the whole is centred in the view, every edge ends in an arrowhead and holds 3:1, a finished or
cancelled node is dimmed and still reads, the focus ring is unlike any state's border, and each
List header sorts its column and says so. Narrow layouts are board_ui_views_test's."""


import json

import pytest
from board_ui_support import contrast as _contrast
from board_ui_support import graph_edges as _edges
from board_ui_support import ground as _ground
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import list_ready_shorts as _ready_shorts
from board_ui_support import rgb as _rgb
from board_ui_support import tasks as _tasks
from browser_support import wait_for

THEMES = ("dark", "light")


@pytest.fixture()
def seeded(read_only_seeded):
    """The module's board: these tests only read it, so one build serves them all."""
    return read_only_seeded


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


def test_every_edge_ends_in_an_arrowhead_and_holds_3_to_1(board_at):
    page, _seed = _graph(board_at)
    heads = _js(
        page,
        "[...document.querySelectorAll('.graph-edge')].map((el) => {"
        " const id = (el.getAttribute('marker-end') || '').match(/^url\\(#(.+)\\)$/)?.[1];"
        " return id && document.getElementById(id)?.tagName; })",
    )
    assert heads and all(head == "marker" for head in heads), heads
    low = []
    for theme in THEMES:
        page("set", "media", theme)
        ground = _ground(page, ".graph-view")
        for what, selector in (("edge", ".graph-edge"), ("arrowhead", "#graph-arrow path")):
            ink = _rgb(str(_js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)})).stroke")))
            if (ratio := _contrast(ink, ground)) < 3:
                low.append(f"{theme} {what} {ratio:.2f}")
    assert low == [], low



@pytest.mark.parametrize("state", ["done", "cancelled"])
def test_a_finished_or_cancelled_node_is_dimmed_and_still_reads(board_at, state):
    page, _seed = _graph(board_at)
    node = f'.graph-node[data-state="{state}"]'
    assert _in_page(page, _js(page, f"document.querySelector({json.dumps(node)})?.id") or "missing")
    look = f"((el) => getComputedStyle(el).borderTopStyle)(document.querySelector({json.dumps(node)}))"
    live = "((el) => getComputedStyle(el).borderTopStyle)(document.querySelector('.graph-node[data-state=\"ready\"]'))"
    assert _js(page, look) == "dashed" and _js(page, live) == "solid"
    low = []
    for theme in THEMES:
        page("set", "media", theme)
        for part in (".graph-title", ".graph-id", ".graph-state"):
            ink = _rgb(str(_js(page, f"getComputedStyle(document.querySelector({json.dumps(node + ' ' + part)})).color")))
            if (ratio := _contrast(ink, _ground(page, node))) < 4.5:
                low.append(f"{theme} {part} {ratio:.2f}")
    assert low == [], low



def test_the_focus_ring_is_unlike_any_state_border(board_at):
    page, _seed = _graph(board_at)
    for theme in THEMES:
        page("set", "media", theme)
        first = _js(page, "document.querySelector('.graph-node').id")
        _js(page, f"document.getElementById({json.dumps(first)}).focus({{focusVisible: true}})")
        ring = _js(
            page,
            "((s) => [s.outlineStyle, s.outlineWidth, s.outlineOffset, s.outlineColor])(getComputedStyle(document.activeElement))",
        )
        assert ring[0] == "solid" and ring[1] == "3px" and float(ring[2].removesuffix("px")) >= 2, ring
        borders = set(_js(page, "[...document.querySelectorAll('.graph-node')].map((el) => getComputedStyle(el).borderTopColor)"))
        accent = _js(page, "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
        assert ring[3] not in borders, (theme, ring[3])
        assert _rgb(ring[3]) != _rgb(str(_js(page, f"(() => {{ const d = document.createElement('div'); d.style.color = {json.dumps(accent)}; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; }})()"))), theme



def _list(board_at):
    page, _seed = board_at("view=list")
    page("set", "viewport", "1600", "1600")  # the List draws only the rows in view
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") == len(_tasks()), "every row")
    return page


def _sorts(page) -> dict[str, str]:
    return _js(page, "Object.fromEntries([...document.querySelectorAll('#list-table th[aria-sort]')].map((th) => [th.querySelector('button').firstChild.textContent, th.getAttribute('aria-sort')]))")


def _titles(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('.list-row .list-title')].map((td) => td.firstChild.textContent)")


def test_the_list_sorts_by_ready_order_first_and_by_any_header_it_is_given(board_at):
    page = _list(board_at)
    assert _sorts(page) == {"Priority": "ascending"}
    rows = "[...document.querySelectorAll('.list-row')].map((el) => el.id)"
    assert _js(page, rows) == [f"row-{short}" for short in _ready_shorts(page)]
    arrow = "(name) => [...document.querySelectorAll('#list-table th')].find((th) => th.textContent.startsWith(name)).querySelector('.list-sort-arrow').textContent"
    press = "(name) => [...document.querySelectorAll('#list-table th button')].find((b) => b.textContent.startsWith(name)).click()"

    _js(page, f"({press})('Title')")
    wait_for(lambda: _sorts(page) == {"Title": "ascending"}, "the title to sort up")
    titles = [task["title"] for task in _tasks()]
    assert _titles(page) == sorted(titles, key=str.casefold)
    assert _js(page, f"({arrow})('Title')") == "▲"
    assert _js(page, f"({arrow})('State')") == ""

    _js(page, f"({press})('Title')")
    wait_for(lambda: _sorts(page) == {"Title": "descending"}, "the title to sort down")
    assert _titles(page) == sorted(titles, key=str.casefold, reverse=True)
    assert _js(page, f"({arrow})('Title')") == "▼"

    # The headers are buttons a keyboard reaches, with a hit area of 24 px at least.
    sizes = _js(page, "[...document.querySelectorAll('#list-table th button')].map((b) => b.getBoundingClientRect().height)")
    assert len(sizes) == 8 and min(sizes) >= 24, sizes

