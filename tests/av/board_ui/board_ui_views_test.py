"""The List and Graph views in a real Chrome driven by agent-browser: the List's virtualised table
of every filtered task, and the Graph's layered nodes with one edge per dependency, both under the
shared filter and selection. Written to hold on the stubs and on the finished components alike: a
view opens through the address, and the store's own state says what a press did.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import re
from datetime import datetime, timedelta
from typing import cast

from avlib import board, views
from avlib.board import joined
from browser_support import wait_for

# The List's order by state (selectors.js WORKFLOW).
WORKFLOW = ("needs_you", "working", "in_review", "ready", "waiting", "done")


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _dispatch(page, action: dict) -> None:
    _js(page, f"window.__board.dispatch({json.dumps(action)})")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(joined.gather())["tasks"]


def _view(seed, state: str, repo: int = 0) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state, repo)
    return next(view for view in _tasks() if view["id"] == bead)


def _stamp(task: dict) -> float:
    """A task's last-activity stamp as a timestamp, for ordering rows as the view does."""
    value = task.get("updated") or ""
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def _workflow(task: dict) -> int:
    """A task's place in the List's default order: what waits on the owner first, Done last."""
    if task["column"] == "needs_you" or task["request"] is not None:
        return 0
    if task["column"] == "todo":
        return WORKFLOW.index("ready" if task["state"] == "ready" else "waiting")
    return WORKFLOW.index(task["column"])


def _ordered(tasks: list[dict]) -> list[dict]:
    """The tasks in the List's row order: workflow, then last activity, newest first."""
    return sorted(tasks, key=lambda task: (_workflow(task), -_stamp(task)))


def _edges(tasks: list[dict]) -> set[tuple[str, str]]:
    """The (prerequisite, dependent) pairs among the tasks the board shows, as uids."""
    uids = {task["uid"] for task in tasks}
    return {(need, task["uid"]) for task in tasks for need in task["needs"] if need in uids}


def _rect(page, element_id: str) -> dict:
    return _js(
        page,
        f"((box) => box && {{ left: box.left, right: box.right, top: box.top, bottom: box.bottom }})"
        f"(document.getElementById({json.dumps(element_id)})?.getBoundingClientRect())",
    )


def _at_end(page, element_id: str) -> bool:
    """Send the virtualised table's scroller to its end and say whether `element_id` is drawn. A
    test polls this: until the table has measured its rows and its viewport, the end it scrolled to
    is not the end, so one scroll can leave the last row undrawn."""
    return _js(
        page,
        "((s) => { s.scrollTop = s.scrollHeight; })(document.querySelector('[data-virtuoso-scroller]'));"
        f" document.getElementById({json.dumps(element_id)}) !== null",
    )


def _box(page, selector: str) -> dict:
    return _js(
        page,
        f"((box) => box && {{ left: box.left, right: box.right, top: box.top, bottom: box.bottom }})"
        f"(document.querySelector({json.dumps(selector)})?.getBoundingClientRect())",
    )


def _rgb(colour: str) -> tuple[int, int, int]:
    """A computed style's `rgb(...)` as (r, g, b)."""
    found = re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", colour)
    assert found is not None, colour
    red, green, blue = found.groups()
    return (int(red), int(green), int(blue))


def _colour(page, script: str) -> tuple[int, int, int]:
    """The `rgb(...)` the computed-style read answers, as (r, g, b)."""
    return _rgb(str(_js(page, script)))


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    """The WCAG contrast ratio of two colours."""

    def lum(rgb) -> float:
        channels = [c / 255 for c in rgb]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((lum(fg), lum(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _ground(page, selector: str) -> tuple[int, int, int]:
    """The first non-transparent background of the element or an ancestor, as the eye sees it."""
    colour = _js(
        page,
        f"(() => {{ let el = document.querySelector({json.dumps(selector)});"
        " while (el) { const c = getComputedStyle(el).backgroundColor;"
        " const parts = (c.match(/^rgba?\\((.+)\\)$/) || [null, ''])[1].split(',').map((s) => s.trim());"
        " if (parts.length === 3 || (parts.length === 4 && parseFloat(parts[3]) > 0)) return c;"
        " el = el.parentElement; } return 'rgb(0, 0, 0)'; })()",
    )
    return _rgb(str(colour))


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


def test_the_graph_draws_each_dependency(board_at):
    page, seed = board_at("view=graph&graph-done=1")
    tasks = _tasks()
    edges = _edges(tasks)
    assert edges, "the seed holds dependencies"
    wait_for(lambda: _js(page, "[...document.querySelectorAll('[id^=\"edge-\"]')].length") == len(edges),
             "one edge per dependency")
    # The default layout runs left to right: every prerequisite's node is left of its dependent's.
    for need, dependent in edges:
        a = next(view["short"] for view in tasks if view["uid"] == need)
        b = next(view["short"] for view in tasks if view["uid"] == dependent)
        before, after = _rect(page, f"node-{a}"), _rect(page, f"node-{b}")
        assert before["left"] + before["right"] < after["left"] + after["right"], (a, b)


def test_selecting_a_node_highlights_its_edges(board_at):
    page, seed = board_at("view=graph&graph-done=1")
    ready = _view(seed, "ready")
    tasks = _tasks()
    wait_for(lambda: _in_page(page, f"node-{ready['short']}"), "the graph to draw")
    _dispatch(page, {"type": "select", "uid": ready["uid"]})
    _dispatch(page, {"type": "openDrawer", "uid": ready["uid"]})
    lit = [(need, dependent) for need, dependent in _edges(tasks) if ready["uid"] in (need, dependent)]
    assert lit, "the ready task heads an edge"
    shorts = {view["uid"]: view["short"] for view in tasks}
    for need, dependent in lit:
        edge = f"edge-{shorts[need]}-{shorts[dependent]}"
        wait_for(lambda edge=edge: "edge-on" in (_js(page, f"document.getElementById({json.dumps(edge)})?.className.baseVal") or ""),
                 "the selected node's edge to light")
    others = [view for view in tasks if view["uid"] != ready["uid"]]
    wait_for(
        lambda: all(
            "graph-dim" in (_js(page, f"document.getElementById('node-{view['short']}')?.className") or "")
            for view in others
        ),
        "every other node to dim",
    )


def test_a_list_row_opens_the_drawer(board_at):
    page, seed = board_at("view=list")
    view = _view(seed, "ready")
    wait_for(lambda: _in_page(page, f"row-{view['short']}"), "the row to draw")
    page("click", f"#row-{view['short']}")
    wait_for(lambda: _state(page, "state.drawer?.uid") == view["uid"], "the drawer to open")
    assert _state(page, "state.selected") == view["uid"]


def test_the_list_names_its_columns_and_orders_its_rows(board_at):
    page, _seed = board_at("view=list")
    # The List virtualises its rows: a window shorter than the table draws only the rows in view.
    page("set", "viewport", "1600", "1600")
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    heads = [name.lower() for name in ("state", "id", "title", "repo", "epic", "agent", "last activity")]
    text = _js(page, "document.getElementById('list-table').querySelector('thead').textContent.toLowerCase()")
    for name in heads:
        assert name in text, name
    expected = [f"row-{view['short']}" for view in _ordered(_tasks())]
    rows = "[...document.querySelectorAll('[id^=\"row-\"]')].map((el) => el.id)"
    drawn = wait_for(
        lambda: _js(page, rows) if len(_js(page, rows)) == len(expected) else None,
        "every row to draw",
    )
    assert drawn == expected


def test_the_list_shares_the_boards_selection(board_at):
    page, seed = board_at("view=list")
    view = _view(seed, "ready")
    wait_for(lambda: _in_page(page, f"row-{view['short']}"), "the row to draw")
    page("click", f"#row-{view['short']}")
    wait_for(lambda: _state(page, "state.selected") == view["uid"], "the row's task to be selected")
    # The view's own switch: an address with no task in it would close the drawer, and the selection with it.
    page("click", "#view-switch-board")
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the card to draw")
    assert _state(page, "state.selected") == view["uid"]


def test_enter_on_a_row_opens_it(board_at):
    page, seed = board_at("view=list")
    view = _view(seed, "ready")
    wait_for(lambda: _in_page(page, f"row-{view['short']}"), "the row to draw")
    page("focus", f"#row-{view['short']}")
    page("press", "Enter")
    wait_for(lambda: _state(page, "state.drawer?.uid") == view["uid"], "the drawer to open")


def test_the_list_keeps_old_done_tasks(board_at, seeded):
    seed = seeded()
    repo = seed.repos[0]
    bead = repo.tracker.bd.create("Shipped a fortnight ago")
    assert repo.tracker.bd.run(["bd", "close", bead, "--reason", "landed long ago"]) == 0
    quiet = (repo.tracker.bd.now - timedelta(days=10)).isoformat()
    repo.tracker.bd.beads[bead].update(created_at=quiet, updated_at=quiet, closed_at=quiet)
    board.refresh(repo.project)
    page, _ = board_at("view=list")
    view = next(view for view in _tasks() if view["id"] == bead)
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    wait_for(lambda: _at_end(page, f"row-{view['short']}"), "the old done task's row at the end")


def test_no_match_says_so_in_the_list(board_at):
    page, _seed = board_at("view=list")
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    page("fill", "#filter-input", "a string no task holds")
    wait_for(lambda: _in_page(page, "list-no-match"), "the no-match line to show")
    assert "no task" in _js(page, "document.getElementById('list-no-match').textContent").lower()


def test_a_graph_node_opens_the_drawer(board_at):
    page, seed = board_at("view=graph&graph-done=1")
    view = _view(seed, "ready")
    wait_for(lambda: _in_page(page, f"node-{view['short']}"), "the node to draw")
    page("click", f"#node-{view['short']}")
    wait_for(lambda: _state(page, "state.drawer?.uid") == view["uid"], "the drawer to open")
    assert _state(page, "state.selected") == view["uid"]


def test_a_wide_graph_scrolls(board_at, seeded):
    seed = seeded()
    repo = seed.repos[0]
    earlier = repo.tracker.bd.create("Chain link 0")
    for link in range(1, 10):
        later = repo.tracker.bd.create(f"Chain link {link}")
        repo.tracker.bd.block(later, earlier)
        earlier = later
    board.refresh(repo.project)
    page, _ = board_at("view=graph&graph-done=1")
    page("set", "viewport", "800", "600")
    last = next(view for view in _tasks() if view["id"] == earlier)
    wait_for(lambda: _in_page(page, f"node-{last['short']}"), "the chain to draw")
    _js(page, "const v = document.querySelector('.graph-view'); v.scrollLeft = v.scrollWidth;")
    box = _rect(page, f"node-{last['short']}")
    frame = _js(
        page,
        "((box) => ({ left: box.left, right: box.right }))"
        "(document.querySelector('.graph-view').getBoundingClientRect())",
    )
    assert box["right"] <= frame["right"] + 1 and box["left"] >= frame["right"] - (frame["right"] - frame["left"])
    assert box["right"] - box["left"] > 0


def test_the_graph_runs_downward_on_a_phone(board_at):
    page, _ = board_at("view=graph&graph-done=1")
    page("set", "viewport", "375", "700")
    tasks = _tasks()
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    for need, dependent in _edges(tasks):
        a = next(view["short"] for view in tasks if view["uid"] == need)
        b = next(view["short"] for view in tasks if view["uid"] == dependent)
        wait_for(lambda a=a: _in_page(page, f"node-{a}"), "the nodes to lay out")
        before, after = _rect(page, f"node-{a}"), _rect(page, f"node-{b}")
        assert before["top"] < after["top"], (a, b)


def test_no_match_says_so_in_the_graph(board_at):
    page, _seed = board_at("view=graph&graph-done=1")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    page("fill", "#filter-input", "a string no task holds")
    wait_for(lambda: _in_page(page, "graph-no-match"), "the no-match line to show")
    assert "no task" in _js(page, "document.getElementById('graph-no-match').textContent").lower()


def test_every_node_scrolls_into_view_on_a_phone(board_at):
    """At 375 px every node a band holds can be scrolled wholly into view, and focusing a node at
    the scroll's other end brings it into view."""
    page, _seed = board_at("view=graph&graph-done=1")
    page("set", "viewport", "375", "700")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    out = _nodes_out_of_view(page)
    assert out == [], out[:5]
    first = _js(page, "document.querySelector('.graph-node').id")
    _js(
        page,
        "const v = document.querySelector('.graph-view');"
        " v.scrollLeft = v.scrollWidth; v.scrollTop = v.scrollHeight;",
    )
    _js(page, f"document.getElementById({json.dumps(first)}).focus()")
    box, view = _rect(page, first), _box(page, ".graph-view")
    assert view["left"] - 1 <= box["left"] and box["right"] <= view["right"] + 1
    assert view["top"] - 1 <= box["top"] and box["bottom"] <= view["bottom"] + 1


def test_a_hundred_nodes_all_scroll_into_view_on_a_phone(board_at):
    """At 375 px on a board of a hundred tasks every node can be scrolled wholly into view."""
    page, _seed = board_at("view=graph&graph-done=1", tasks=100)
    page("set", "viewport", "375", "700")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    out = _nodes_out_of_view(page)
    assert out == [], out[:5]


def test_every_state_pill_reads(board_at):
    """Every state's pill in the List keeps its text at 4.5:1 on the table's ground, in both
    themes."""
    page, _seed = board_at("view=list")
    # The List virtualises its rows: a window shorter than the table draws only the rows in view.
    page("set", "viewport", "1600", "1600")
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    states = {
        "ready", "starting", "waiting", "held", "working", "needs_you", "failed", "stopped",
        "in_review", "done", "cancelled",
    }
    wait_for(
        lambda: _js(
            page,
            "[...new Set([...document.querySelectorAll('.list-mark')]"
            ".map((el) => el.dataset.state))].length",
        )
        == len(states),
        "every state's pill to draw",
    )
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        for state in states:
            sel = f'.list-mark[data-state="{state}"]'
            ink = _colour(page, f"getComputedStyle(document.querySelector({json.dumps(sel)})).color")
            ratio = _contrast(ink, _ground(page, sel))
            if ratio < 4.5:
                low.append(f"{theme} {state} {ratio:.2f}")
    assert low == [], low


def test_a_dimmed_node_still_reads_and_the_dimming_ends(board_at):
    """A dimmed node's words keep 4.5:1 in both themes; the dimming ends when the drawer closes, and
    a selection the filter hides dims nothing."""
    page, seed = board_at("view=graph&graph-done=1")
    ready = _view(seed, "ready")
    other = next(view for view in _tasks() if view["uid"] != ready["uid"])
    wait_for(lambda: _in_page(page, f"node-{ready['short']}"), "the graph to draw")
    _dispatch(page, {"type": "select", "uid": ready["uid"]})
    _dispatch(page, {"type": "openDrawer", "uid": ready["uid"]})
    dimmed = f"#node-{other['short']}"
    wait_for(
        lambda: "graph-dim" in (_js(page, f"document.querySelector('{dimmed}').className") or ""),
        "the other node to dim",
    )
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        # The words' contrast as painted: the title's ink, mixed at the node's own opacity over
        # its ground.
        painted = _js(
            page,
            f"(() => {{ const el = document.querySelector('{dimmed}');"
            " return [getComputedStyle(el.querySelector('.graph-title')).color,"
            " getComputedStyle(el).opacity]; })()",
        )
        ink, alpha = _rgb(str(painted[0])), float(painted[1])
        ground = _ground(page, dimmed)
        mix = (round(alpha * c + (1 - alpha) * g) for c, g in zip(ink, ground, strict=True))
        mixed = cast(tuple[int, int, int], tuple(mix))
        ratio = _contrast(mixed, ground)
        if ratio < 4.5:
            low.append(f"{theme} {ratio:.2f}")
    assert low == [], low
    _dispatch(page, {"type": "closeDrawer"})
    wait_for(
        lambda: not _js(page, "document.querySelectorAll('.graph-dim').length"),
        "the dimming to end with the drawer",
    )
    # A selection the filter hides dims nothing.
    # Closing the drawer took the selection with it: select the task again as a click does.
    _dispatch(page, {"type": "select", "uid": ready["uid"]})
    _dispatch(page, {"type": "openDrawer", "uid": ready["uid"]})
    wait_for(lambda: _state(page, "state.drawer?.uid") == ready["uid"], "the drawer to reopen")
    page("fill", "#filter-input", other["title"])
    wait_for(lambda: _in_page(page, f"node-{other['short']}"), "the other node under the filter")
    assert not _in_page(page, f"node-{ready['short']}")
    assert _state(page, "state.selected") == ready["uid"]
    assert _js(page, "document.querySelectorAll('.graph-dim').length") == 0


def test_a_nodes_state_and_edges_read_in_words(board_at):
    """A node carries its state in words a screen reader gets in its name — a mark that is no colour
    alone — and its description says what it waits on and what waits on it."""
    page, seed = board_at("view=graph&graph-done=1")
    ready = _view(seed, "ready")
    waiting = _view(seed, "waiting")
    wait_for(lambda: _in_page(page, f"node-{ready['short']}"), "the graph to draw")
    for view in _tasks():
        mark = _js(
            page,
            f"document.getElementById('node-{view['short']}')?.querySelector('.graph-state')"
            "?.textContent?.trim()",
        )
        assert mark == view["label"], (view["short"], mark)
    _dispatch(page, {"type": "select", "uid": waiting["uid"]})
    _dispatch(page, {"type": "openDrawer", "uid": waiting["uid"]})
    waits = _js(
        page,
        f"(() => {{ const n = document.getElementById('node-{waiting['short']}');"
        " const ref = n?.getAttribute('aria-describedby');"
        " return ref ? document.getElementById(ref).textContent : null; })()",
    )
    assert waits and "waits on" in waits and ready["id"] in waits, waits
    held_by = _js(
        page,
        f"(() => {{ const n = document.getElementById('node-{ready['short']}');"
        " const ref = n?.getAttribute('aria-describedby');"
        " return ref ? document.getElementById(ref).textContent : null; })()",
    )
    assert held_by and waiting["id"] in held_by and "waits on it" in held_by, held_by


def test_tab_moves_through_the_nodes_in_layout_order(board_at):
    """Tab walks the nodes band by band — the order the layout draws, not the order the task list
    holds — then the unlinked nodes under their heading row by row."""
    page, _seed = board_at("view=graph&graph-done=1")
    page("set", "viewport", "1100", "700")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    expected = _js(
        page,
        "(() => { const head = document.getElementById('graph-loose-head')?.getBoundingClientRect().top ?? Infinity;"
        " const nodes = [...document.querySelectorAll('.graph-node')]"
        " .map((el) => ({ id: el.id, box: el.getBoundingClientRect() }));"
        " const bands = new Map();"
        " for (const n of nodes.filter((n) => n.box.top < head)) {"
        " (bands.get(n.box.left) ?? bands.set(n.box.left, []).get(n.box.left)).push(n); }"
        " const rows = nodes.filter((n) => n.box.top >= head)"
        " .sort((a, b) => a.box.top - b.box.top || a.box.left - b.box.left);"
        " return [...bands.entries()].sort((a, b) => a[0] - b[0])"
        " .flatMap(([, list]) => list.sort((a, b) => a.box.top - b.box.top)).concat(rows).map((n) => n.id); })()",
    )
    assert len(expected) > 3
    page("focus", f"#{expected[0]}")
    seen = []
    for _ in expected[1:]:
        page("press", "Tab")
        now = _js(page, "document.activeElement?.id || ''")
        if not str(now).startswith("node-"):
            break
        seen.append(now)
    assert seen == expected[1 : 1 + len(seen)]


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


def test_tab_brings_each_focused_node_wholly_into_view_on_a_phone(board_at):
    """At 375 px a node that takes focus is scrolled to the nearest edge so that it is wholly in
    view: real Tab keys through every node leave none cut by the view's edge."""
    page, _seed = board_at("view=graph&graph-done=1")
    page("set", "viewport", "375", "700")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    cut = _tabbed_nodes_left_cut(page)
    assert cut == [], cut[:5]


def test_tab_brings_each_of_a_hundred_nodes_wholly_into_view_on_a_phone(board_at):
    """At 375 px on a board of a hundred tasks every node Tab focuses is wholly in view."""
    page, _seed = board_at("view=graph&graph-done=1", tasks=100)
    page("set", "viewport", "375", "700")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    cut = _tabbed_nodes_left_cut(page)
    assert cut == [], cut[:5]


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


def test_a_nodes_three_lines_fit_on_a_phone_and_roomy(board_at):
    """A node's three lines — id, title, state — are each whole at 375 px and at 1280 px: the id
    does not wrap, the title is cut with an ellipsis when long, and nothing is clipped
    vertically."""
    page, _seed = board_at("view=graph&graph-done=1")
    wait_for(lambda: _in_page(page, "graph-svg"), "the graph to draw")
    node_width = "document.querySelector('.graph-node').style.width"
    for width, narrow in (("375", True), ("1280", False)):
        page("set", "viewport", width, "700")
        wait_for(
            lambda narrow=narrow: (_js(page, node_width) == "190px") is not narrow,
            f"the graph to lay out at {width} px",
        )
        short = _lines_not_whole(page)
        assert short == [], (width, short[:3])


def test_the_table_tells_its_size(board_at):
    """The virtualised table carries the full row count and each row its index; the scroller is no
    tab stop of its own."""
    page, _seed = board_at("view=list", tasks=100)
    wait_for(lambda: _in_page(page, "list-table"), "the list table to draw")
    total = len(_tasks())
    count = _js(page, "document.getElementById('list-table').getAttribute('aria-rowcount')")
    assert int(count or -1) == total + 1, count
    head = _js(page, "document.querySelector('#list-table thead tr')?.getAttribute('aria-rowindex')")
    assert int(head or -1) == 1, head
    first = _ordered(_tasks())[0]
    first_index = _js(
        page, f"document.getElementById('row-{first['short']}')?.getAttribute('aria-rowindex')"
    )
    assert int(first_index or -1) == 2, first_index
    last = _ordered(_tasks())[-1]
    wait_for(lambda: _at_end(page, f"row-{last['short']}"), "the last task's row at the end")
    last_index = _js(
        page, f"document.getElementById('row-{last['short']}')?.getAttribute('aria-rowindex')"
    )
    assert int(last_index or -1) == total + 1, last_index
    tab = _js(page, "document.querySelector('[data-virtuoso-scroller]').tabIndex")
    assert tab == -1, tab
