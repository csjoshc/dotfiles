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


def test_tab_walks_a_card_its_summary_and_back(board_at):
    """Real Tab presses: a card's focus reaches its summary's button and Shift+Tab walks back.
    j patrols the cards and carries the focus and the group's one tab stop."""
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
    page("press", "Shift+Tab")
    wait_for(lambda: _focused(page) == first, "Shift+Tab from the button to the card")

    # j moves the focus and the one stop to the next card, and its summary opens there.
    page("press", "j")
    wait_for(lambda: _focused(page) == second, "j to the next card")
    wait_for(lambda: _in_page(page, f"summary-{second[5:]}"), "the second summary")
    page("press", "Tab")
    wait_for(lambda: _focused(page) == f"{second}-action-start", "the second summary's button")
    stops = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.tabIndex)")
    assert stops.count(0) == 1, stops


@pytest.mark.parametrize("group", ["none", "epic"])
def test_j_walks_every_card_of_the_seeded_board_with_one_tab_stop(board_at, seeded, group):
    """Real presses on the seeded board with Done unfolded, in each grouping: the cards are one tab
    stop, and j visits every drawn card once, moving the stop with the selection. A card whose
    summary has no button included: an epic's bead, a Waiting, a Starting and a Done task."""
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

    wait_for(every_card, "a card for every task shown")
    # Nothing is selected yet: the first card is the group's one stop.
    stops = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.tabIndex)")
    assert stops.count(0) == 1, stops

    # j from the page walks the order; every drawn card comes once, then the last holds.
    _js(page, "document.activeElement?.blur?.()")
    hits, last = [], None
    for _ in range(len(_tasks()) + 2):
        page("press", "j")
        selected = _js(page, "document.querySelector('.card.selected')?.id ?? ''")
        if selected == last:
            break
        last = selected
        if selected in drawn:
            hits.append(selected)
    assert len(hits) == len(drawn) and set(hits) == drawn, (hits, drawn)
    stops = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.tabIndex)")
    assert stops.count(0) == 1, stops

    # The focused card is the stop, and the next press carries both: the draw before the focus is
    # not the last word. The page itself is never the focus along the way.
    page("focus", f"#{hits[0]}")
    page("press", "j")
    wait_for(lambda: _focused(page) == hits[1], "j to carry the focus")
    assert _js(page, "document.querySelector('.card.selected')?.id ?? ''") == hits[1]
    assert _focused(page) != "BODY"
    stops = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.tabIndex)")
    assert stops.count(0) == 1, stops
