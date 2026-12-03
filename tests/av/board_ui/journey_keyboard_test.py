"""The board run with the keyboard alone in a real Chrome driven by agent-browser: Tab, Shift+Tab,
Enter, Esc and the arrows, nothing else — a task started and a permission answered with no mouse;
every modal holding Tab inside; every overlay handing the focus back; the tooltips, the filter,
the List and the Graph, Done's fold, the whole ring of stops and the focus never hidden.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips. A press, a focus or a wait is never scripted: what the keys do is what
the tests read.
"""

import json

import pytest
from avlib import acp, act
from avlib.routes import board_stream
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    store_state as _state,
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


@pytest.fixture(autouse=True)
def _activity_feed():
    """The live half of the feed: agent entries reach the board page through the one activity
    listener, which `server.serve` sets to `board_stream.activity` and the `listeners` fixture —
    `server.listen` alone — leaves unset. These tests wire it as serve does."""
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


def _focused(page) -> str:
    """The focused element's id, or its tag when it has none."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def _focus_id(page, element_id: str) -> bool:
    return _js(page, f"document.activeElement?.id === {json.dumps(element_id)}")


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _press(page, key: str) -> str:
    """One press of `key`: the focused element's id or tag after it."""
    page("press", key)
    return _focused(page)


def _tab_to(page, element_id: str, limit: int = 150) -> None:
    """Tab presses until `element_id` holds the focus, so every reach is the keyboard's own."""
    for _ in range(limit):
        if _focus_id(page, element_id):
            return
        page("press", "Tab")
    raise AssertionError(f"Tab never reached {element_id}; last focused: {_focused(page)}")


def _board_up(page) -> None:
    """The board's own DOM drawn before the first press: a press while the page still loads reaches
    nothing and the focus may never enter it."""
    until(page, "document.getElementById('filter-input') !== null", "the board")


def _back_to(page, element_id: str, limit: int = 150) -> None:
    """Shift+Tab presses until `element_id` holds the focus."""
    for _ in range(limit):
        if _focus_id(page, element_id):
            return
        page("press", "Shift+Tab")
    raise AssertionError(f"Shift+Tab never reached {element_id}; last focused: {_focused(page)}")


# Whether an element shows where the focus is: the browser's own `auto` outline, a set outline, or a
# box shadow. `_ring` asks it of the focused element; the walk below reads it with the stop's id.
RING = (
    "((el) => { if (!el || el === document.body) return false; const css = getComputedStyle(el);"
    " const width = parseFloat(css.outlineWidth) || 0;"
    " return (css.outlineStyle !== 'none' && (css.outlineStyle === 'auto' || width > 0))"
    " || (css.boxShadow !== 'none' && css.boxShadow !== ''); })"
)


def _ring(page) -> bool:
    """The focused element shows a focus ring: the browser's own `auto` outline, a set outline, or a
    box shadow — any of the three shows where the focus is."""
    return _js(page, f"{RING}(document.activeElement)")


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"


def test_a_task_is_started_with_tab_and_enter_alone(board_at, seeded, subtests):
    seed = seeded()
    page, _ = board_at(repos=1)
    _board_up(page)
    bead = seed.task("ready")
    view = _view(bead)
    card = f"card-{view['short']}"
    until(page, f"document.getElementById({json.dumps(card)}) !== null", "the card")

    with subtests.test("tab reaches the board in order"):
        # The landmarks of the walk, in the order the journey names them: the views, the tools,
        # New task, the filter and its selects, and the first card.
        order = [
            "view-switch-board",
            "view-switch-list",
            "view-switch-graph",
            "group-switch-none",
            "group-switch-epic",
            "header-needs-you",
            "header-notify",
            "header-attention",
            "header-new-task",
            "av-theme",
            "av-help",
            "zoom-out",
            "zoom-reset",
            "zoom-in",
            "av-fold",
            "filter-input",
            "filter-state",
            "filter-repo",
            "filter-epic",
            "filter-agent",
            "filter-time",
        ]
        stops, missing = [], []
        while _focused(page) != card:
            page("press", "Tab")
            # The stop and whether it shows a focus ring, in one round trip.
            stop, ringed = _js(
                page,
                f"[document.activeElement?.id || document.activeElement?.tagName || 'none',"
                f" {RING}(document.activeElement)]",
            )
            stops.append(stop)
            if not ringed:
                missing.append(stop)
            assert len(stops) < 80, stops
        seen = iter(stops)
        for stop in order:
            assert stop in seen, f"{stop} was not reached in order; stops: {stops}"
        # Every stop of the walk shows a focus ring.
        assert not missing, f"stops with no focus ring: {missing}"

    with subtests.test("the summary's button is one Tab away"):
        assert _focus_id(page, card)
        until(page, f"document.getElementById({json.dumps(f'summary-{view['short']}')}) !== null", "the summary")
        stop = _press(page, "Tab")
        assert stop == f"{card}-action-{view['primary']}", stop
        assert _ring(page), "the summary's button shows no focus ring"

    with subtests.test("Enter opens the drawer and focus follows"):
        _back_to(page, card)
        page("press", "Enter")
        drawer = f"drawer-{view['short']}"
        until(page, f"document.getElementById({json.dumps(drawer)}) !== null", "the drawer")
        assert _js(page, "document.querySelector('.drawer')?.contains(document.activeElement)"), _focused(page)

    with subtests.test("the action is pressed with Enter"):
        start = f"drawer-{view['short']}-action-start"
        _tab_to(page, start)
        assert _ring(page), "Start shows no focus ring"
        page("press", "Enter")
        wait_for(
            lambda: (next((v for v in _tasks() if v["id"] == bead), None) or {}).get("agent") is not None,
            "the task's agent on the board",
        )

    with subtests.test("Esc closes and focus returns"):
        page("press", "Escape")
        until(page, f"document.getElementById({json.dumps(f'drawer-{view['short']}')}) === null", "the drawer to close")
        assert _focus_id(page, card), _focused(page)
        # The selection went with the drawer.
        assert _state(page, "state.selected") is None
