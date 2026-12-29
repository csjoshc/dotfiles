"""The List and the Graph at a desktop's 1280x800 on the seeded board: the List fits the window, its
title cut to one line with the whole on hover, ids without the repo's prefix while one repo is
shown, rows by workflow, and a waiting row naming its first blocker and a count; the Graph leaves
the done tasks out until "Show done", folds them into a count on the task that needs them, opens a
graph too big for the window at full size with its columns top-aligned and the view at its top,
fitted only when asked, and one that nearly fits fitted."""

import json

from avlib.board import live
from board_ui_support import (
    dispatch as _dispatch,
)
from board_ui_support import in_page as _in_page
from board_ui_support import (
    js as _js,
)
from board_ui_support import list_ready_shorts as _ready_shorts
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import workflow_order as _workflow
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
    wait_for(lambda: (_cell(page, task["short"], 4) or {}).get("title") == LONG, "the long title")
    cell = _cell(page, task["short"], 4)
    # One line, cut: the text is wider than the cell that shows it, and the cell stays in the view.
    assert cell["inner"] > cell["outer"], cell
    view = "document.querySelector('.list-view')"
    assert _js(page, f"{view}.scrollWidth <= {view}.clientWidth + 1")
    assert cell["right"] <= _js(page, f"{view}.getBoundingClientRect().right") + 1
    assert _js(page, "document.querySelector('.list-title').getBoundingClientRect().height") < 40
    # The title's column takes what the others leave: it is the widest but the state's, which is
    # sized to its widest pill (the blocked ones name their blocker).
    widths = _js(page, "[...document.querySelectorAll('#list-table th')].map((th) => th.offsetWidth)")
    assert widths[3] == max(widths[1:3] + widths[4:]), widths


def test_ids_lose_the_repo_prefix_while_one_repo_is_shown(board_at):
    page, seed = _list(board_at, repos=1)
    for task in _tasks():
        wait_for(lambda task=task: _in_page(page, f"row-{task['short']}"), "the row")
        prefix = f"{seed.repos[0].name}-"
        assert _cell(page, task["short"], 3)["text"] == task["id"].removeprefix(prefix), task["id"]



def test_ids_stay_whole_with_two_repos(board_at):
    page, _seed = _list(board_at)
    tasks = _tasks()
    assert len({task["repo"] for task in tasks}) == 2
    for task in tasks[:4]:
        wait_for(lambda task=task: _in_page(page, f"row-{task['short']}"), "the row")
        assert _cell(page, task["short"], 3)["text"] == task["id"]



def test_the_list_runs_in_bd_ready_order(board_at):
    page, _seed = _list(board_at)
    tasks = _tasks()
    rows = _js(page, "[...document.querySelectorAll('.list-row')].map((row) => row.id.slice(4))")
    # The table virtualises, so the drawn rows are a prefix of the full ready order,
    # computed in-page from the store (selectors rule, no Python tuple copy).
    expected = _ready_shorts(page)
    assert rows == expected[: len(rows)], rows
    by_short = {task["short"]: task for task in tasks}
    assert not by_short[rows[0]].get("blocked") and any(task.get("blocked") for task in tasks)


def test_a_header_press_sorts_the_list_by_workflow(board_at):
    page, _seed = _list(board_at)
    page("click", "#list-table th:first-child .list-sort")
    wait_for(
        lambda: _js(page, "document.querySelector('#list-table th:first-child').getAttribute('aria-sort')") == "ascending",
        "the state sort",
    )
    tasks = _tasks()
    rows = _js(page, "[...document.querySelectorAll('.list-row')].map((row) => row.id.slice(4))")
    step = {task["short"]: _workflow(task) for task in tasks}
    drawn = [step[short] for short in rows]
    assert drawn == sorted(drawn), list(zip(rows, drawn, strict=True))



def test_a_waiting_row_names_its_first_blocker_and_counts_the_rest(board_at):
    page, _seed = _list(board_at)
    task = next(view for view in _tasks() if view["state"] == "waiting")
    label = "Waiting on 1a4.13 +2"
    _dispatch(page, {"type": "task", "payload": {"task": {**task, "label": label}}})
    wait_for(lambda: (_cell(page, task["short"], 1) or {}).get("text") == label, "the waiting label")
    assert _cell(page, task["short"], 1)["title"] == label



def test_a_row_shows_its_priority_chip_and_labels(board_at, seeded):
    seed = seeded()
    repo = seed.repos[0]
    bead = repo.tracker.bd.create("A labelled task", priority=0, labels=["ticket", "stage"])
    live.refresh(repo.project)
    page, _seed = _list(board_at)
    task = next(view for view in _tasks() if view["id"] == bead)
    wait_for(lambda: _in_page(page, f"row-{task['short']}"), "the row")
    assert _js(page, f"document.querySelector('#row-{task['short']} .list-priority').textContent") == "P0"
    assert _js(page, f"document.querySelector('#row-{task['short']} .list-ready')?.textContent") == "ready"
    labels = _js(page, f"[...document.querySelectorAll('#row-{task['short']} .list-label')].map((e) => e.textContent)")
    assert labels == ["ticket", "stage"]


def test_a_blocked_row_names_its_blocker_inline_and_opens_it(board_at):
    page, _seed = _list(board_at)
    task = next(view for view in _tasks() if view["blocked_by"])
    blocker = next(view for view in _tasks() if view["uid"] == task["blocked_by"])
    # The blocked task sorts last: narrow the list to it so its row is drawn.
    page("fill", "#filter-input", task["id"])
    wait_for(lambda: _in_page(page, f"row-{task['short']}"), "the blocked row")
    # A blocked row that is not waiting still names its blocker inline.
    _dispatch(page, {"type": "task", "payload": {"task": {**task, "state": "working", "label": "Working"}}})
    wait_for(
        lambda: blocker["id"] in (_cell(page, task["short"], 1) or {}).get("text", ""),
        "the inline blocker id",
    )
    page("click", f"#row-{task['short']} .list-blocked")
    wait_for(lambda: _state(page, "state.drawer?.uid") == blocker["uid"], "the blocker's drawer")


def test_the_list_groups_by_priority_and_folds_with_a_count(board_at, seeded):
    seed = seeded()
    repo = seed.repos[0]
    bead = repo.tracker.bd.create("A P0 task", priority=0)
    live.refresh(repo.project)
    page, _seed = board_at("view=list")
    page("select", "#list-group", "priority")
    task = next(view for view in _tasks() if view["id"] == bead)
    wait_for(lambda: _in_page(page, "list-group-p0"), "the P0 group")
    count = sum(1 for view in _tasks() if view["priority"] == 0)
    head = _js(
        page,
        "(() => { const b = document.getElementById('list-group-p0');"
        " return { text: b.textContent, expanded: b.getAttribute('aria-expanded') }; })()",
    )
    assert str(count) in head["text"] and head["expanded"] == "true"
    wait_for(lambda: _in_page(page, f"row-{task['short']}"), "the P0 row")
    page("click", "#list-group-p0")
    wait_for(lambda: not _in_page(page, f"row-{task['short']}"), "the folded P0 row")
    assert _js(page, "document.getElementById('list-group-p0').getAttribute('aria-expanded')") == "false"
    assert _js(page, "localStorage.getItem('av-board-list-group')") == "priority"
    page("click", "#list-group-p0")
    wait_for(lambda: _in_page(page, f"row-{task['short']}"), "the P0 row again")


def test_no_match_explains_the_filter_and_offers_clear_or_widen(board_at):
    page, _seed = board_at("view=list")
    _dispatch(page, {"type": "setFilter", "field": "state", "value": "needs_you"})
    page("fill", "#filter-input", "no task holds this")
    wait_for(lambda: _in_page(page, "list-no-match"), "the no-match line")
    text = _js(page, "document.getElementById('list-no-match').textContent")
    assert "state needs_you" in text and 'search "no task holds this"' in text
    page("click", "#list-widen")
    wait_for(lambda: _state(page, "state.query") == "", "the search to widen")
    assert _state(page, "state.filters.state") == "needs_you"
    page("fill", "#filter-input", "no task holds this")
    wait_for(lambda: _in_page(page, "list-no-match"), "the no-match line again")
    page("click", "#list-clear")
    wait_for(lambda: _state(page, "state.filters.state") == "", "the filters to clear")
    wait_for(lambda: _in_page(page, "list-table"), "the rows")
    # A search alone is widened too: Widen drops the text before any facet.
    page("fill", "#filter-input", "no task holds this")
    wait_for(lambda: _in_page(page, "list-no-match"), "the search-only no-match")
    page("click", "#list-widen")
    wait_for(lambda: _state(page, "state.query") == "", "the search to widen")
    wait_for(lambda: _in_page(page, "list-table"), "the rows again")


def test_one_repo_drops_the_repo_column_and_the_state_column_fits_its_widest_pill(board_at):
    page, _seed = _list(board_at, repos=1)
    # Tall enough that every row draws, the widest pill among them.
    page("set", "viewport", "1280", "1600")
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") == len(_tasks()), "every row")
    heads = _js(page, "[...document.querySelectorAll('#list-table th')].map((th) => th.innerText.trim())")
    assert "Repo" not in heads, heads
    assert _js(page, "document.querySelector('.list-row').children.length") == len(heads)
    # Every pill shows whole, and the column is no wider than the widest of them and its padding.
    fit = _js(
        page,
        "(() => { const marks = [...document.querySelectorAll('.list-mark')];"
        " const cell = marks[0].parentElement, pad = parseFloat(getComputedStyle(cell).paddingLeft) * 2;"
        " return { cut: marks.filter((m) => m.scrollWidth > m.clientWidth + 1).map((m) => m.innerText),"
        " widest: Math.max(...marks.map((m) => m.getBoundingClientRect().width)) + pad,"
        " column: document.querySelector('#list-table th').getBoundingClientRect().width }; })()",
    )
    assert not fit["cut"], fit
    assert fit["widest"] - 1 <= fit["column"] <= fit["widest"] + 16, fit
    # An epic's cell holds the epic's whole name as its tooltip.
    epic = heads.index("Epic") + 1
    cells = _js(
        page,
        f"[...document.querySelectorAll('.list-row td:nth-child({epic})')]"
        ".map((td) => [td.innerText, td.getAttribute('title')])",
    )
    named = [cell for cell in cells if cell[0] != "—"]
    assert named and all(text == title for text, title in named), cells



def _graph(board_at, fragment="view=graph", **seed):
    page, seeded = board_at(fragment, **seed)
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.graph-node').length") > 0, "the nodes")
    return page, seeded


def _nodes(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('.graph-node')].map((el) => el.id)")


def test_the_graph_hides_the_done_tasks_until_asked_and_counts_them(board_at):
    page, _seed = _graph(board_at)
    tasks = _tasks()
    done = [task for task in tasks if task["column"] == "done"]
    assert done, "the seed holds done tasks"
    wait_for(lambda: len(_nodes(page)) == len(tasks) - len(done), "the open nodes alone")
    assert not {f"node-{task['short']}" for task in done} & set(_nodes(page))
    # The open task that needs a done one says so on its node and in its description.
    uids = {task["uid"] for task in done}
    needing = next(task for task in tasks if task["column"] != "done" and uids & set(task["needs"]))
    count = len(uids & set(needing["needs"]))
    node = f"document.getElementById('node-{needing['short']}')"
    assert _js(page, f"{node}.querySelector('.graph-folded')?.innerText") == f"+{count} done"
    assert "done prerequisite" in _js(page, f"{node}.querySelector('.graph-waits').textContent")
    assert _js(page, "document.querySelector('label:has(#graph-done)').innerText.trim()") == f"Show done ({len(done)})"
    # Shown, every task draws, the count goes, and the address keeps the choice.
    page("click", "#graph-done")
    wait_for(lambda: len(_nodes(page)) == len(tasks), "every node")
    assert _js(page, f"{node}.querySelector('.graph-folded')") is None
    wait_for(lambda: "graph-done=1" in _js(page, "location.hash"), "the choice in the address")



def test_an_edited_address_shows_and_hides_the_done_tasks_and_the_fit(board_at):
    page, _seed = _graph(board_at, "view=graph&group=none")
    tasks = _tasks()
    shown = len(tasks) - sum(task["column"] == "done" for task in tasks)
    wait_for(lambda: len(_nodes(page)) == shown, "the open nodes alone")
    _js(page, "location.hash = 'view=graph&group=none&graph-done=1&graph-fit=1'")  # as typed
    wait_for(lambda: len(_nodes(page)) == len(tasks), "every node")
    assert _js(page, "document.getElementById('graph-fit').checked") is True
    _js(page, "location.hash = 'view=graph&group=none'")
    wait_for(lambda: len(_nodes(page)) == shown, "the done nodes hidden again")
    assert _js(page, "document.getElementById('graph-fit').checked") is False
    assert "graph-" not in _js(page, "location.hash")



def _rect(page, selector: str) -> dict:
    return _js(
        page,
        f"((b) => b && {{ left: b.left, right: b.right, top: b.top, bottom: b.bottom }})"
        f"(document.querySelector({json.dumps(selector)})?.getBoundingClientRect())",
    )


def _scale(page) -> float:
    return _js(page, "new DOMMatrix(getComputedStyle(document.querySelector('.graph-plane')).transform).a")


def test_a_graph_too_big_for_the_window_opens_at_full_size_at_its_top(board_at):
    page, seed = board_at("view=board")
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.card').length") > 0, "the cards")
    ready = next(view for view in _tasks() if view["id"] == seed.task("ready"))
    # Fifteen tasks wait on the ready one: their column is far taller than the window.
    for n in range(15):
        task = {**ready, "uid": f"{ready['repo']}/ux-{n}", "id": f"ux-{n}", "short": f"ux-{n}", "title": f"Waiter {n}",
                "state": "waiting", "label": "Waiting", "needs": [ready["uid"]], "dependents": [], "layer": 1}
        _dispatch(page, {"type": "task", "payload": {"task": task}})
    _dispatch(page, {"type": "setView", "view": "graph"})
    wait_for(lambda: _in_page(page, "node-ux-14"), "the graph")
    view = "document.querySelector('.graph-view')"
    # Full size: every word reads, and the view scrolls to the rest.
    assert _scale(page) == 1
    assert _js(page, f"{view}.scrollHeight > {view}.clientHeight + 1")
    # The columns are top-aligned, not centred on the tallest, so the view opens at its top with
    # the first column's top node wholly in it (a graph narrower than the view stays centred across).
    assert _js(page, f"{view}.scrollTop") == 0
    # Each linked column (the nodes over the unlinked tasks' heading, by their left) starts at one top.
    tops = _js(
        page,
        "(() => { const head = document.getElementById('graph-loose-head')?.getBoundingClientRect().top ?? Infinity;"
        " const tops = {}; for (const el of document.querySelectorAll('.graph-node')) {"
        " const b = el.getBoundingClientRect(); if (b.top >= head) continue;"
        " tops[Math.round(b.left)] = Math.min(tops[Math.round(b.left)] ?? Infinity, b.top); }"
        " return Object.values(tops); })()",
    )
    assert len(tops) > 1 and len(set(tops)) == 1, tops
    frame, node = _rect(page, ".graph-view"), _rect(page, ".graph-node")
    assert frame["top"] <= node["top"] < frame["top"] + 60 and node["bottom"] <= frame["bottom"], (frame, node)
    assert frame["left"] <= node["left"] and node["right"] <= frame["right"], (frame, node)
    assert _js(page, "document.getElementById('graph-fit').checked") is False
    # Fit to view is the owner's choice: the whole shows, drawn smaller, and the address keeps it.
    page("click", "#graph-fit")
    wait_for(lambda: _scale(page) < 0.8, "the fitted graph")
    assert _js(page, f"{view}.scrollHeight <= {view}.clientHeight + 1 && {view}.scrollWidth <= {view}.clientWidth + 1")
    wait_for(lambda: "graph-fit=1" in _js(page, "location.hash"), "the choice in the address")



def test_a_graph_that_fits_nearly_whole_is_fitted_without_asking(board_at):
    # The seeded board, done tasks shown, holds at full size or a little under in 1280x800.
    page, _seed = _graph(board_at, "view=graph&graph-done=1")
    view = "document.querySelector('.graph-view')"
    wait_for(lambda: len(_nodes(page)) == len(_tasks()), "every node")
    assert _scale(page) >= 0.8
    assert _js(page, f"{view}.scrollHeight <= {view}.clientHeight + 1 && {view}.scrollWidth <= {view}.clientWidth + 1")
    # The unlinked tasks' heading reads in sentence case, as it is written.
    head = "document.getElementById('graph-loose-head')"
    assert _js(page, f"{head}.innerText") == "Not linked to another task"
    assert _js(page, f"getComputedStyle({head}).textTransform") == "none"



def test_the_list_is_a_grid_and_a_space_press_opens_the_row(board_at):
    """The table is a grid with a name, and a row, which is the tab stop, opens on Space as on Enter."""
    page, _seed = _list(board_at)
    assert _js(page, "document.querySelector('#list-table').getAttribute('role')") == "grid"
    assert _js(page, "document.querySelector('#list-table').getAttribute('aria-label')") == "Tasks"
    task = _tasks()[0]
    wait_for(lambda: _in_page(page, f"row-{task['short']}"), "the row")
    _js(page, f"document.getElementById('row-{task['short']}').focus()")
    page("press", "Space")
    wait_for(lambda: _in_page(page, f"drawer-{task['short']}"), "the drawer")


def test_a_board_card_and_a_graph_node_open_on_space(board_at):
    """A board card is a button and a graph node a gridcell; Space opens either, as Enter does."""
    page, _seed = board_at()
    task = _tasks()[0]
    wait_for(lambda: _in_page(page, f"card-{task['short']}"), "the card")
    assert _js(page, f"document.getElementById('card-{task['short']}').getAttribute('role')") == "button"
    _js(page, f"document.getElementById('card-{task['short']}').focus()")
    page("press", "Space")
    wait_for(lambda: _in_page(page, f"drawer-{task['short']}"), "the drawer's card")
    page("press", "Escape")
    page("click", "#view-switch-graph")
    wait_for(lambda: _js(page, "document.querySelector('.graph-node') !== null"), "a graph node")
    # The graph is no ARIA grid (its nodes are buttons, positioned on a canvas with no rows);
    # the List table above is the grid. Pin the button semantics the nodes actually carry.
    assert _js(page, "document.querySelector('.graph-node').tagName") == "BUTTON"
    assert _js(page, "document.querySelector('.graph-node').getAttribute('aria-pressed')") is not None
    short = _js(page, "document.querySelector('.graph-node').id.slice('node-'.length)")
    _js(page, f"document.getElementById('node-' + {json.dumps(short)}).focus()")
    page("press", "Space")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), "the node's drawer")


def test_a_scrolled_graph_draws_only_the_nodes_in_view(board_at):
    """Past the overscan, nodes off the scrolled viewport are not drawn; scrolling on brings
    the far ones in and lets the near ones go."""
    page, _seed = board_at(tasks=120)
    page("set", "viewport", "375", "812")
    page("click", "#view-switch-graph")
    _js(page, "window.__board.dispatch({ type: 'setGraphDone', on: true })")
    ids = lambda: _js(page, "[...document.querySelectorAll('.graph-node')].map((el) => el.id)")
    total = len(_tasks())
    wait_for(lambda: 0 < len(ids()) < total, "the first window of nodes")
    first = ids()
    chosen = first[1]
    page("click", f"#{chosen}")
    wait_for(lambda: _in_page(page, f"drawer-{chosen.removeprefix('node-')}"), "the chosen node's drawer")
    page("press", "Escape")
    _js(page, "document.querySelector('.graph-view').scrollLeft = document.querySelector('.graph-view').scrollWidth")
    assert _js(page, "document.querySelector('.graph-view').scrollLeft") > 0
    wait_for(lambda: ids() and ids()[0] != first[0], "the far nodes")
    assert first[0] not in ids()
    # The selected node stays drawn wherever the scroll leaves it, and scrolling back redraws the near ones.
    assert chosen in ids()
    _js(page, "document.querySelector('.graph-view').scrollLeft = 0")
    wait_for(lambda: first[0] in ids(), "the near nodes again")
