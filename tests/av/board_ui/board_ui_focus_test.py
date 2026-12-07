"""Keyboard focus on the Board view in a real Chrome: Enter opening a focused card, focus reaches
the summary's button, and Tab walking cards and summaries. The seeded board and the page come
from this directory's conftest."""


import board_seed
import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    stamp_close as _stamp_close,
)
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _focused(page) -> str:
    """The id of the element that holds the focus, or its tag when it has no id."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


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


def _stop(page) -> tuple[str, bool]:
    """Where the focus rests a frame after a press: the element's id (its tag when it has none), and
    whether that is on the board, a card's summary included."""
    stop, on_board = _js(
        page,
        "new Promise((done) => requestAnimationFrame(() => { const el = document.activeElement;"
        " done([el?.id || el?.tagName || 'none', Boolean(el?.closest('.board-canvas, .card-summary'))]); }))",
    )
    return stop, on_board


def test_enter_on_a_focused_card_opens_it(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("focus", f"#{card}")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, f"drawer-{view['short']}"), "the drawer to open")
    assert _state(page, "state.drawer?.uid") == view["uid"]


def test_focus_shows_the_summary_and_reaches_its_button(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("focus", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary to open")
    page("press", "Tab")
    wait_for(
        lambda: _js(page, f"document.activeElement?.id === 'card-{view['short']}-action-start'"),
        "the focus to land on the summary's button",
    )


def test_tab_walks_a_card_its_summary_and_the_next_card(board_at):
    """Real Tab presses: a card's focus reaches its summary's button, then the next card, and
    Shift+Tab walks back; the focus never lands on the page itself."""
    page, _ = board_at(repos=1, tasks=2)
    first, second = (f"card-{view['short']}" for view in _tasks())
    wait_for(lambda: _in_page(page, first), "the cards")
    page("click", "#col-todo-quickadd-input")
    assert _focused(page) == "col-todo-quickadd-input"

    page("press", "Tab")
    wait_for(lambda: _focused(page) == first, "Tab to reach the first card")
    wait_for(lambda: _in_page(page, f"summary-{first[5:]}"), "the summary to open")
    button = f"{first}-action-start"
    page("press", "Tab")
    wait_for(lambda: _focused(page) == button, "Tab to reach the summary's button")
    page("press", "Tab")
    wait_for(lambda: _focused(page) == second, "Tab to reach the next card")

    page("press", "Shift+Tab")
    wait_for(lambda: _focused(page) == first, "Shift+Tab back to the card")
    page("press", "Tab")
    wait_for(lambda: _focused(page) == button, "Tab to the button again")
    page("press", "Shift+Tab")
    wait_for(lambda: _focused(page) == first, "Shift+Tab from the button to the card")

    # On to the page's last stop, the second card's button: no press of the way rests on the page.
    for _ in range(3):
        page("press", "Tab")
        assert _focused(page) != "BODY", "the page itself took the focus"
    assert _focused(page) == f"{second}-action-start", _focused(page)


@pytest.mark.parametrize("group", ["none", "epic"])
def test_tab_walks_every_card_of_the_seeded_board(board_at, seeded, group):
    """Real presses on the seeded board with Done unfolded, in each grouping: from the filter field
    Tab visits every card once, in page order, and leaves the board, and Shift+Tab walks them back.
    No stop holds the focus on two presses running, a card whose summary has no button included: an
    epic's bead, a Waiting, a Starting and a Done task."""
    seed = seeded()
    _stamp_close(seed, 1, seed.task("done", 1), 1)
    page, _ = board_at(f"group={group}")
    drawn = {
        f"card-{view['short']}"
        for view in _tasks()
        if not (group == "epic" and view["is_epic"]) and (view["column"] != "done" or board_seed.recent(view))
    }
    if group == "epic":
        # Idle epics start folded to their band: every lane opened first.
        wait_for(lambda: _in_page(page, "lanes-fold"), "the board")
        if _js(page, "document.getElementById('lanes-fold').textContent") == "Expand all":
            page("click", "#lanes-fold")
    else:
        wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "the board")
    for fold in _js(page, "[...document.querySelectorAll('.col-fold')].map((el) => el.id)"):
        page("click", f"#{fold}")

    def every_card():
        found = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.id)")
        return found if set(found) == drawn else None

    cards = wait_for(every_card, "a card for every task shown")
    page("click", "#filter-input")
    back = cards[::-1]
    for key, expected in (("Tab", cards), ("Shift+Tab", back)):
        stops = _walk(page, key)
        # The board's last card is the page's last stop (the folded panel takes none): past it the
        # browser's own chrome has the keyboard, and the page's focus stays where it was, so the walk
        # back starts from the card before it.
        if key == "Tab" and stops[-2:] == [cards[-1], cards[-1]]:
            stops.pop()
            assert [stop for stop in stops if stop in drawn] == expected, (key, stops)
            back[:] = back[1:]
            continue
        assert all(a != b for a, b in zip(stops, stops[1:], strict=False)), f"{key} stayed on {stops[-1]}: {stops}"
        assert [stop for stop in stops if stop in drawn] == expected, (key, stops)
        assert not _stop(page)[1], f"{key} never left the board: {stops}"
