"""The List and the Graph at a desktop's 1280x800 on the seeded board: the List fits the window, its
title cut to one line with the whole on hover, ids without the repo's prefix while one repo is
shown, rows by workflow, and a waiting row naming its first blocker and a count; the Graph leaves
the done tasks out until "Show done", folds them into a count on the task that needs them, and opens
a graph too big for the window fitted to it and centred."""

import json

from board_ui_views_test import _dispatch, _in_page, _js, _tasks, _workflow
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


def test_ids_lose_the_repo_prefix_while_one_repo_is_shown(board_at):
    page, seed = _list(board_at, repos=1)
    for task in _tasks():
        wait_for(lambda task=task: _in_page(page, f"row-{task['short']}"), "the row")
        prefix = f"{seed.repos[0].name}-"
        assert _cell(page, task["short"], 2)["text"] == task["id"].removeprefix(prefix), task["id"]


def test_ids_stay_whole_with_two_repos(board_at):
    page, _seed = _list(board_at)
    tasks = _tasks()
    assert len({task["repo"] for task in tasks}) == 2
    for task in tasks[:4]:
        wait_for(lambda task=task: _in_page(page, f"row-{task['short']}"), "the row")
        assert _cell(page, task["short"], 2)["text"] == task["id"]


def test_the_list_runs_by_workflow(board_at):
    page, _seed = _list(board_at)
    tasks = _tasks()
    states = _js(page, "[...document.querySelectorAll('.list-row')].map((row) => row.id.slice(4))")
    step = {task["short"]: _workflow(task) for task in tasks}
    drawn = [step[short] for short in states]
    assert drawn == sorted(drawn), list(zip(states, drawn, strict=True))
    assert drawn[0] == 0 and 5 in drawn


def test_a_waiting_row_names_its_first_blocker_and_counts_the_rest(board_at):
    page, _seed = _list(board_at)
    task = next(view for view in _tasks() if view["state"] == "waiting")
    label = "Waiting on 1a4.13, 1a4.14, 1a4.15"
    _dispatch(page, {"type": "task", "payload": {"task": {**task, "label": label}}})
    wait_for(lambda: (_cell(page, task["short"], 1) or {}).get("text") == "Waiting on 1a4.13 +2", "the brief label")
    assert _cell(page, task["short"], 1)["title"] == label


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


def test_a_graph_too_big_for_the_window_opens_fitted_and_centred(board_at):
    page, _seed = _graph(board_at, tasks=100)
    view = "document.querySelector('.graph-view')"
    wait_for(lambda: len(_nodes(page)) >= 100, "the nodes")
    # Nothing to scroll: the whole shows, drawn smaller.
    assert _js(page, f"{view}.scrollHeight <= {view}.clientHeight + 1 && {view}.scrollWidth <= {view}.clientWidth + 1")
    scale = _js(page, "new DOMMatrix(getComputedStyle(document.querySelector('.graph-plane')).transform).a")
    assert 0.35 <= scale < 1, scale
    boxes = _js(
        page,
        "[...document.querySelectorAll('.graph-node')].map((el) => { const b = el.getBoundingClientRect();"
        " return [b.left, b.right, b.top, b.bottom]; })",
    )
    frame = _js(page, f"((b) => [b.left, b.right, b.top, b.bottom])({view}.getBoundingClientRect())")
    left = min(box[0] for box in boxes) - frame[0]
    right = frame[1] - max(box[1] for box in boxes)
    top = min(box[2] for box in boxes) - frame[2]
    bottom = frame[3] - max(box[3] for box in boxes)
    assert abs(top - bottom) <= 24 and abs(left - right) <= 24, (left, right, top, bottom)
    # Fit off, it draws at full size and scrolls.
    page("click", "#graph-fit")
    wait_for(lambda: _js(page, f"{view}.scrollHeight > {view}.clientHeight + 1"), "the full-size graph to scroll")
    assert _js(page, "getComputedStyle(document.querySelector('.graph-plane')).transform") == "none"
