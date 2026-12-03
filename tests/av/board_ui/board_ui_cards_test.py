"""The Board view's columns, cards, lanes, summary, selection and quick-add in a real Chrome driven
by agent-browser: each check of the ticket's acceptance table on the seeded board. A starting state
is reached through the address or an id of the frame, never through a control another ticket draws.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
from datetime import timedelta

import board_seed
import pytest
from avlib import act, board, views
from avlib.board import joined
from avlib.routes import board_stream
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    read as _read,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_waits import until
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])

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


def _stamp_close(seed, repo: int, bead: str, days: float) -> None:
    """Move a closed bead's close to `days` before the time the page reads."""
    seed.repos[repo].tracker.bd.beads[bead]["closed_at"] = (board_seed.NOW - timedelta(days=days)).isoformat()
    board.refresh(seed.repos[repo].project)  # as a watcher process leaves it
    board_stream.watched(seed.repos[repo].project)  # and the server's watch sees the snapshot move


def _close_ago(seed, repo: int, title: str, days: float) -> str:
    """A closed bead in the repo's tracker, its close stamped `days` before now."""
    bd = seed.repos[repo].tracker.bd
    bead = bd.create(title)
    assert bd.run(["bd", "close", bead, "--reason", "closed for the test"]) == 0
    _stamp_close(seed, repo, bead, days)
    return bead


def _cards(page, views: list[dict]) -> dict[str, dict | None]:
    """Each task's card as the page draws it, in one round trip for the whole board: the column it is
    in, and the title with the id first of the marks under it; None when no card is drawn. Done is
    unfolded when this is read: an older close draws none."""
    reads = {}
    for view in views:
        card = json.dumps(f"card-{view['short']}")
        reads[view["short"]] = (
            f"(() => {{ const card = document.getElementById({card}); if (!card) return null;"
            " return { col: card.closest('.col')?.dataset.col ?? null,"
            " title: card.querySelector('.card-title')?.textContent ?? null,"
            " mark: card.querySelector('.card-meta .card-id')?.textContent ?? null }; })()"
        )
    return _read(page, **reads)


def test_five_columns_of_minimal_cards(board_at):
    page, seed = board_at()
    until(page, "document.getElementById('col-todo') !== null", "the board to load")
    page("click", "#col-done-fold")
    until(page, "!document.getElementById('col-done').classList.contains('folded')", "Done to unfold")
    heads = _js(page, "[...document.querySelectorAll('.col-head')].map((el) => el.id)")
    assert heads == HEADS
    assert _js(page, "[...document.querySelectorAll('.col')].map((el) => el.id)") == [*COL_ID.values()]
    views = _tasks()
    drawn = _cards(page, views)
    for view in views:
        card = drawn[view["short"]]
        if view["column"] == "done" and not board_seed.recent(view):
            assert card is None, view["id"]
            continue
        assert card is not None and card["col"] == view["column"], view["id"]
        # The title on top, the id first of the marks under it.
        assert (card["title"], card["mark"]) == (view["title"], view["id"])
def _open_tip(page, head: str, end: str = "") -> str:
    """Open a column's tip with the pointer on its head and answer the tip's id; the view is
    scrolled sideways to `end` (its start or its end) first when one is named. The head is no tab
    stop: a screen reader hears what the tip says as the head's description."""
    tip = f"{head.removesuffix('-head')}-tip"
    if end:
        left = "0" if end == "start" else "view.scrollWidth"
        _js(page, f"(() => {{ const view = document.querySelector('.board-view'); view.scrollLeft = {left}; return 1; }})()")
    page("hover", f"#{head}")
    until(page, f"document.getElementById({json.dumps(tip)}) !== null", f"the tip of {head}")
    return tip


def _close_tip(page, tip: str) -> None:
    """Take the pointer and the focus off the head and wait for its tip to go."""
    page("mouse", "move", "1", "1")
    _js(page, "document.activeElement?.blur()")
    until(page, f"document.getElementById({json.dumps(tip)}) === null", f"{tip} to close")
def _focused(page) -> str:
    """The id of the element that holds the focus, or its tag when it has no id."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")
def _stop(page) -> tuple[str, bool]:
    """Where the focus rests a frame after a press: the element's id (its tag when it has none), and
    whether that is on the board, a card's summary included."""
    stop, on_board = _js(
        page,
        "new Promise((done) => requestAnimationFrame(() => { const el = document.activeElement;"
        " done([el?.id || el?.tagName || 'none', Boolean(el?.closest('.board-canvas, .card-summary'))]); }))",
    )
    return stop, on_board


def _walk(page, key: str) -> list[str]:
    """Real presses of `key` until the focus has crossed the board and left it: each stop, in order.
    The walk ends early at a stop that held the focus on the press before."""
    stops: list[str] = []
    crossing = False
    for _ in range(150):
        page("press", key)
        stop, on_board = _stop(page)
        stops.append(stop)
        if stops[-2:-1] == [stop] or (crossing and not on_board):
            break
        crossing = crossing or on_board
    return stops
def _resting_box(page, tip: str) -> dict:
    """The tip's box once two reads a frame apart agree, with the window's size and whether the
    element at the box's centre is the tip itself."""
    read = (
        "new Promise((done) => requestAnimationFrame(() => {"
        f" const tip = document.getElementById({json.dumps(tip)});"
        " if (!tip) return done(null);"
        " const box = tip.getBoundingClientRect();"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " done({ left: box.left, top: box.top, right: box.right, bottom: box.bottom,"
        " wide: document.documentElement.clientWidth, high: document.documentElement.clientHeight,"
        " onTop: tip.contains(at) }); }))"
    )
    seen: list = []

    def rests():
        seen.append(_js(page, read))
        return seen[-1] if len(seen) > 1 and seen[-1] == seen[-2] else None

    return wait_for(rests, f"{tip} to rest")
