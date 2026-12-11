"""The Board view's epic lanes in a real Chrome: lane heads and progress, the lane head opening its
drawer, and lane element ids staying unique. The seeded board and the page come from this
directory's conftest."""

import json

import pytest
from avlib import views
from avlib.act import hooks
from avlib.board import joined, live
from avlib.routes import board_stream
from board_ui_support import (
    card_column as _card_column,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])

# The board's columns: each view's `column` value and the element id of the column that holds it.
COLUMNS = views.rules()["columns"]
COL_ID = {
    "todo": "col-todo",
    "working": "col-working",
    "needs_you": "col-needs-you",
    "in_review": "col-in-review",
    "done": "col-done",
}
HEADS = [f"{col}-head" for col in COL_ID.values()]


def _epics() -> list[dict]:
    """The epic entries the board's API answers now."""
    return views.snapshot(joined.gather())["epics"]


def _lane(entry: dict) -> str:
    """The element id of an epic's lane: it is built from the short of the epic's own bead, the first
    of the entry's uids, which names one task on the board whatever the epic's title is."""
    [short] = [view["short"] for view in _tasks() if view["uid"] == entry["uids"][0]]
    return f"lane-{short}"



def test_epic_lanes_show_progress(board_at):
    page, seed = board_at("group=epic")
    tasks = _tasks()
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes to draw")
    lanes = _js(page, "[...document.querySelectorAll('.lane')].map((el) => el.id)")
    epics = _epics()
    assert lanes == [*(_lane(entry) for entry in epics), "lane-none"]
    for entry in epics:
        lane = _lane(entry)
        children = [v for v in tasks if v["epic"] == entry["key"] and not v["is_epic"]]
        done = sum(v["column"] == "done" for v in children)
        head = _js(page, f"document.getElementById('{lane}-head')?.textContent ?? ''")
        assert entry["title"] in head and f"{done}/{len(children)}" in head, (entry["key"], head)
        width = _js(page, f"document.querySelector('#{lane}-progress i')?.style.width")
        assert width is not None and abs(float(width[:-1]) - 100 * done / len(children)) < 0.01, width
        assert all(_card_column(page, view) for view in children)
    loose = [v for v in tasks if not v["epic"] and not v["is_epic"]]
    assert loose
    for view in loose:
        if view["column"] == "done":
            # Done stays folded in the lanes: no card, recent or not.
            assert not _in_page(page, f"card-{view['short']}"), view["id"]
            continue
        found = _js(page, f"document.getElementById('card-{view['short']}')?.closest('.lane')?.id")
        assert found == "lane-none", (view["id"], found)


def test_a_lane_head_opens_the_epics_drawer(board_at):
    page, seed = board_at("group=epic")
    [entry] = _epics()
    lane = _lane(entry)
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head's button")
    assert not _in_page(page, "lane-none-open")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the epic's drawer")
    assert _state(page, "state.drawer?.uid") == entry["uids"][0]


def test_by_epic_keeps_the_columns_and_the_add_task_button(board_at):
    """By epic, a board with no epic keeps its columns under the one row of heads, its loose Add task
    button opens New task, and no "No epic" heading names what no task has."""
    page, seed = board_at("group=epic", repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "lane-none-col-todo"), "the columns")
    assert not _in_page(page, "lane-none-head")
    for col in COL_ID.values():
        head = f"{col}-head"
        assert page("is", "visible", f"#{head}")["visible"], head
        assert "0" in _js(page, f"document.getElementById({json.dumps(head)}).textContent")
    assert page("is", "visible", "#col-todo-add")["visible"]
    page("click", "#col-todo-add")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title")
    page("fill", "#new-task-title", "The first task")
    page("click", "#new-task-create")
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed word")
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#lane-none-col-todo .card-title')]"
        ".some((el) => el.textContent === 'The first task')",
    )
    wait_for(card, "the card in the loose lane")


def test_a_shared_epics_head_opens_the_repo_in_view(board_at):
    page, seed = board_at("group=epic")
    [entry] = _epics()
    lane = _lane(entry)
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the first repo's epic drawer")
    assert _state(page, "state.drawer?.uid") == entry["uids"][0]

    page, _ = board_at("group=epic&repo=south")
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head under the filter")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the second repo's epic drawer")
    at = entry["repos"].index("south")
    assert _state(page, "state.drawer?.uid") == entry["uids"][at]


def test_lanes_have_no_duplicate_ids(board_at):
    """By epic, each lane's columns carry ids of their own, and every `aria-controls` on the board
    names exactly one element."""
    page, _ = board_at("group=epic")
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes")
    dups = _js(
        page,
        "[...document.querySelectorAll('.board-canvas [id]')].map((el) => el.id)"
        ".filter((id, at, all) => all.indexOf(id) !== at)",
    )
    assert dups == [], dups
    stray = _js(
        page,
        "[...document.querySelectorAll('.board-canvas [aria-controls]')]"
        ".filter((el) => document.querySelectorAll('#' + CSS.escape(el.getAttribute('aria-controls'))).length !== 1)"
        ".map((el) => el.id)",
    )
    assert stray == [], stray


def test_epics_of_one_slug_share_no_id(board_at, seeded):
    """Two epics whose titles come to one slug, and two whose titles hold no ASCII letter or digit:
    each lane's ids come from its epic's own bead, so no id repeats in the page and every
    `aria-controls` names one element."""
    seed = seeded()
    bd = seed.repos[0].tracker.bd
    for title in ("Ship v1.0", "Ship v1 0", "修正する", "設計する"):
        bd.create(f"A child of {title}", parent=bd.create(title, kind="epic"))
    live.refresh(seed.repos[0].project)
    page, _ = board_at("group=epic")
    lanes = "[...document.querySelectorAll('.lane')].map((el) => el.id)"
    repeated = (
        "[...new Set([...document.querySelectorAll('[id]')].map((el) => el.id)"
        ".filter((id, at, all) => all.indexOf(id) !== at))]"
    )
    wait_for(lambda: len(_js(page, lanes)) == 6, "the five epics' lanes and the loose one")
    assert _js(page, repeated) == []
    stray = _js(
        page,
        "[...document.querySelectorAll('[aria-controls]')]"
        ".filter((el) => document.querySelectorAll('#' + CSS.escape(el.getAttribute('aria-controls'))).length !== 1)"
        ".map((el) => el.id)",
    )
    assert stray == [], stray
    assert _js(page, lanes) == [*(_lane(entry) for entry in _epics()), "lane-none"]

    # Two more made while the page is open: no snapshot names their beads, and their lanes share no id.
    for title in ("Plan a.b", "Plan a b"):
        bd.create(f"A child of {title}", parent=bd.create(title, kind="epic"))
    live.refresh(seed.repos[0].project)
    board_stream.watched(seed.repos[0].project)
    wait_for(lambda: len(_js(page, lanes)) == 8, "the two new epics' lanes")
    assert _js(page, repeated) == []
