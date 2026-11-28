"""The board run with the keyboard alone in a real Chrome driven by agent-browser: Tab, Shift+Tab,
Enter, Esc and the arrows, nothing else — a task started and a permission answered with no mouse;
every modal holding Tab inside; every overlay handing the focus back; the tooltips, the filter,
the List and the Graph, Done's fold, the whole ring of stops and the focus never hidden.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips. A press, a focus or a wait is never scripted: what the keys do is what
the tests read.
"""

import json
import time

import pytest
from avlib import acp, act, pulls, views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])


@pytest.fixture(autouse=True)
def _activity_feed():
    """The live half of the feed: agent entries reach the board page through the one activity
    listener, which `server.serve` sets to `board_events.activity` and the `listeners` fixture —
    `server.listen` alone — leaves unset. These tests wire it as serve does."""
    acp.listen(board_events.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def gh(seeded, monkeypatch):
    """gh's view of one pull request, answered from the seed's host in memory: open and mergeable at
    HEAD, the commit the seed's git leaves the pull's head at."""
    seed = seeded()
    said = {"mergeable": "MERGEABLE"}

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        shown = pull | {"title": "The seeded board's page", "baseRefName": "main", "headRefOid": HEAD}
        return json.dumps(shown | said)

    monkeypatch.setattr(pulls, "_view", view)
    return said


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def _focused(page) -> str:
    """The focused element's id, or its tag when it has none."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def _focus_id(page, element_id: str) -> bool:
    return _js(page, f"document.activeElement?.id === {json.dumps(element_id)}")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


# How long a permission card or a confirm takes no press after its content shows (the components'
# own GUARD): a press inside it does nothing, so a test presses once it has passed.
GUARD = 0.6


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
    wait_for(lambda: _in_page(page, "filter-input"), "the board")
    page.shot("board-loaded")


def _back_to(page, element_id: str, limit: int = 150) -> None:
    """Shift+Tab presses until `element_id` holds the focus."""
    for _ in range(limit):
        if _focus_id(page, element_id):
            return
        page("press", "Shift+Tab")
    raise AssertionError(f"Shift+Tab never reached {element_id}; last focused: {_focused(page)}")


def _ring(page) -> bool:
    """The focused element shows a focus ring: the browser's own `auto` outline, a set outline, or a
    box shadow — any of the three shows where the focus is."""
    return _js(
        page,
        "((el) => { if (!el || el === document.body) return false; const css = getComputedStyle(el);"
        " const width = parseFloat(css.outlineWidth) || 0;"
        " return (css.outlineStyle !== 'none' && (css.outlineStyle === 'auto' || width > 0))"
        " || (css.boxShadow !== 'none' && css.boxShadow !== ''); })"
        "(document.activeElement)",
    )


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"


def test_a_task_is_started_with_tab_and_enter_alone(board_at, seeded, subtests):
    seed = seeded()
    page, _ = board_at(repos=1)
    _board_up(page)
    bead = seed.task("ready")
    view = _view(bead)
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")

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
            "header-theme",
            "header-help",
            "zoom-out",
            "zoom-reset",
            "zoom-in",
            "header-new-task",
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
            stop = _focused(page)
            stops.append(stop)
            if not _ring(page):
                missing.append(stop)
            assert len(stops) < 80, stops
        seen = iter(stops)
        for stop in order:
            assert stop in seen, f"{stop} was not reached in order; stops: {stops}"
        # Every stop of the walk shows a focus ring.
        assert not missing, f"stops with no focus ring: {missing}"

    with subtests.test("the summary's button is one Tab away"):
        assert _focus_id(page, card)
        wait_for(lambda: _in_page(page, f"summary-{view['short']}"), "the summary")
        page.shot("card-summary")
        stop = _press(page, "Tab")
        assert stop == f"{card}-action-{view['primary']}", stop
        assert _ring(page), "the summary's button shows no focus ring"

    with subtests.test("Enter opens the drawer and focus follows"):
        _back_to(page, card)
        page("press", "Enter")
        drawer = f"drawer-{view['short']}"
        wait_for(lambda: _in_page(page, drawer), "the drawer")
        page.shot("drawer-open")
        assert _js(page, "document.querySelector('.drawer')?.contains(document.activeElement)"), _focused(page)

    with subtests.test("the action is pressed with Enter"):
        start = f"drawer-{view['short']}-action-start"
        _tab_to(page, start)
        assert _ring(page), "Start shows no focus ring"
        page("press", "Enter")
        wait_for(
            lambda: next((v for v in _tasks() if v["id"] == bead), {}).get("agent") is not None,
            "the task's agent on the board",
        )

    with subtests.test("Esc closes and focus returns"):
        page("press", "Escape")
        wait_for(lambda: not _in_page(page, f"drawer-{view['short']}"), "the drawer to close")
        assert _focus_id(page, card), _focused(page)
        assert _state(page, "state.selected") == view["uid"]


def test_tab_stays_inside_each_modal(board_at, seeded, gh):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)

    def traps(dialog: str) -> None:
        # A base-ui focus guard is part of the trap: it holds the focus for a beat on the wrap, and
        # it never leaves the dialog.
        inside = (
            f"document.activeElement.closest({json.dumps('#' + dialog)}) !== null"
            " || document.activeElement.hasAttribute('data-base-ui-focus-guard')"
        )
        first = _focused(page)
        seen, wrapped = {first}, False
        for _ in range(20):
            page("press", "Tab")
            assert _js(page, inside), f"Tab left {dialog}: {_focused(page)}"
            if _focused(page) == first:
                wrapped = True
                break
            seen.add(_focused(page))
        assert wrapped, f"Tab never wrapped inside {dialog}; stops: {sorted(seen)}"
        assert len(seen) > 1, f"{dialog} holds one stop"

    # New task: Tab to its tool, Enter opens the dialog. The plan it reads for the repo lands after
    # the popup does, and its re-draw can move a stop mid-press — the walk waits for it.
    _tab_to(page, "header-new-task")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "new-task-dialog"), "the New task dialog")
    page.shot("new-task-dialog")
    wait_for(
        lambda: _js(page, "document.querySelectorAll('#new-task-agent option').length > 0"),
        "the repo's plan in the dialog",
    )
    traps("new-task-dialog")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")

    # Cancel: the working task's drawer, its Cancel pressed with Enter.
    working = _view(seed.task("working"))
    _tab_to(page, f"card-{working['short']}")
    page("press", "Enter")
    drawer = f"drawer-{working['short']}"
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page.shot("drawer-open")
    _tab_to(page, f"{drawer}-action-cancel")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "confirm-cancel"), "the Cancel dialog")
    # Its effects list lands after the popup does — the walk waits for it as the plan does.
    wait_for(lambda: _in_page(page, "confirm-cancel-effects"), "what a cancel will do")
    page.shot("cancel-dialog")
    traps("confirm-cancel")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "confirm-cancel"), "the dialog to close")
    # The focus is the Cancel button's again, and its tip is a layer of its own: the first Esc lets
    # the tip go, the second lets the drawer.
    tip = f"{drawer}-action-cancel-tip"
    if wait_for(lambda: _in_page(page, tip), "the button's tip", seconds=3, fail=False):
        page("press", "Escape")
        wait_for(lambda: not _in_page(page, tip), "the tip to hide")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, drawer), "the drawer to close")

    # Merge: the In review task's drawer, its Merge pressed with Enter.
    review = _view(seed.task("in_review"))
    _tab_to(page, f"card-{review['short']}")
    page("press", "Enter")
    drawer = f"drawer-{review['short']}"
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page.shot("drawer-open")
    _tab_to(page, f"{drawer}-action-merge")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "confirm-merge"), "the Merge dialog")
    wait_for(lambda: _in_page(page, "confirm-merge-pull"), "the pull request in the dialog")
    page.shot("merge-dialog")
    traps("confirm-merge")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "confirm-merge"), "the dialog to close")


def test_each_overlay_returns_focus_to_its_opener(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)

    # The attention panel, opened from its tool with Enter: Esc closes it and the focus is the
    # tool's again.
    _tab_to(page, "header-attention")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "attention-panel"), "the attention panel")
    page.shot("attention-panel")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "attention-panel"), "the panel to close")
    assert _focus_id(page, "header-attention"), _focused(page)

    # The help overlay the same way: its root and a Close, which is all the stub draws. Esc closes
    # it and the focus is the tool's again.
    _tab_to(page, "header-help")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay")
    page.shot("help-overlay")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "help-overlay"), "the overlay to close")
    assert _focus_id(page, "header-help"), _focused(page)


def test_tooltips_show_on_focus(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)

    def tip_shows(element_id: str, tip_read: str) -> None:
        _tab_to(page, element_id)
        wait_for(lambda: _js(page, tip_read), f"the tip of {element_id}")
        page("press", "Escape")
        wait_for(lambda: not _js(page, tip_read), f"the tip of {element_id} to hide")
        assert _focus_id(page, element_id), _focused(page)

    # A tool's tip.
    theme_tip = "document.querySelector('.tool-tip')?.checkVisibility() === true"
    tip_shows("header-theme", theme_tip)
    # A column's (i) tip.
    tip_shows("col-todo-info", "document.getElementById('col-todo-tip')?.checkVisibility() === true")

    # An action button's tip, with the drawer open: Esc hides the tip and nothing else.
    view = _view(seed.task("ready"))
    _tab_to(page, f"card-{view['short']}")
    page("press", "Enter")
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page.shot("drawer-open")
    button = f"{drawer}-action-cancel"
    _tab_to(page, button)
    wait_for(lambda: _in_page(page, f"{button}-tip"), "the button's tip")
    page.shot("button-tip")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"{button}-tip"), "the tip to hide")
    assert _in_page(page, drawer), "Esc closed the drawer"
    assert _focus_id(page, button), _focused(page)
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, drawer), "the drawer to close")


def test_a_filter_is_chosen_with_keys(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    repo = seed.repos[0]
    chosen = [view["short"] for view in _tasks() if view["repo"] == repo.key]

    def menu_up() -> bool:
        # A closed menu may still be mounted: what matters is that it is out of view.
        return _js(page, "!!document.getElementById('filter-repo-menu')?.checkVisibility()")

    _tab_to(page, "filter-repo")
    page("press", "Enter")
    wait_for(menu_up, "the repo menu")
    page.shot("repo-menu")
    page("press", "ArrowDown")
    page("press", "Enter")
    wait_for(lambda: _state(page, "state.filters.repo") == repo.key, "the repo filter")
    wait_for(
        lambda: _js(page, "document.querySelectorAll('.card').length") == len(chosen),
        "the repo's cards",
    )
    cards = _js(page, "[...document.querySelectorAll('.card')].map((el) => el.id)")
    assert sorted(cards) == sorted(f"card-{short}" for short in chosen), cards

    # The open list takes Esc and nothing changes.
    page("press", "Enter")
    wait_for(menu_up, "the repo menu again")
    page("press", "ArrowDown")
    page("press", "Escape")
    wait_for(lambda: not menu_up(), "the menu to close")
    assert _state(page, "state.filters.repo") == repo.key


def test_the_list_and_graph_open_a_task_with_enter(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("ready"))
    drawer = f"drawer-{view['short']}"

    def opens_and_returns(element: str) -> None:
        _tab_to(page, element)
        page("press", "Enter")
        wait_for(lambda: _in_page(page, drawer), "the drawer")
        page.shot("drawer-open")
        page("press", "Escape")
        wait_for(lambda: not _in_page(page, drawer), "the drawer to close")
        assert _focus_id(page, element), _focused(page)
        assert _state(page, "state.selected") == view["uid"]

    _tab_to(page, "view-switch-list")
    page("press", "Enter")
    row = f"row-{view['short']}"
    wait_for(lambda: _in_page(page, row), "the list")
    page.shot("list-view")
    opens_and_returns(row)

    _tab_to(page, "view-switch-graph")
    page("press", "Enter")
    node = f"node-{view['short']}"
    wait_for(lambda: _in_page(page, node), "the graph")
    page.shot("graph-view")
    opens_and_returns(node)


def test_a_permission_is_answered_with_keys(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("needs_you"))
    card = f"card-{view['short']}"
    drawer = f"drawer-{view['short']}"

    _tab_to(page, card)
    wait_for(lambda: _in_page(page, f"summary-{view['short']}"), "the summary")
    page.shot("card-summary")
    assert view["primary"] == "answer", view
    _tab_to(page, f"{card}-action-answer")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page.shot("drawer-open")
    allow = f"{drawer}-action-allow"
    wait_for(lambda: _in_page(page, allow), "Allow once")
    page.shot("permission-card")
    time.sleep(GUARD + 0.2)
    _tab_to(page, allow)
    page("press", "Enter")
    wait_for(
        lambda: next(
            (v for v in _tasks() if v["uid"] == view["uid"]), {}
        ).get("request") is None,
        "the request to be answered",
    )
    # The section is drawn always; the card in it is what the request leaves behind.
    assert not _js(page, f"document.getElementById({json.dumps(drawer + '-permission')}).childElementCount"), (
        "the permission card is still drawn"
    )


def test_nothing_traps_the_keyboard(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("needs_you"))
    card = f"card-{view['short']}"
    drawer = f"drawer-{view['short']}"
    _tab_to(page, card)
    page("press", "Enter")
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page.shot("drawer-open")

    # From the page's own top, Tab all the way round: the focus passes the drawer's controls,
    # comes round to the first stop, and never rests twice on one place. A BODY read is the
    # browser's own chrome between the last stop and the first.
    _back_to(page, "view-switch-board")
    first = _focused(page)
    stops = []
    for _ in range(300):
        page("press", "Tab")
        stops.append(_focused(page))
        if _focused(page) == first:
            break
    assert stops[-1] == first, f"Tab never came round again: {stops}"
    drawers = [stop for stop in stops if stop.startswith(drawer)]
    assert drawers, f"the walk never entered the drawer: {stops}"
    consecutive = [a for a, b in zip(stops, stops[1:], strict=False) if a == b != "BODY"]
    assert not consecutive, f"focus stayed on a stop: {consecutive}"


def test_done_unfolds_with_the_keyboard(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    done = _view(seed.task("done"))
    _tab_to(page, "col-done-fold")
    assert _attr(page, "col-done-fold", "aria-expanded") == "false"
    page("press", "Enter")
    wait_for(lambda: _attr(page, "col-done-fold", "aria-expanded") == "true", "Done unfolded")
    page.shot("done-unfolded")
    wait_for(lambda: _in_page(page, f"card-{done['short']}"), "Done's card")
    page("press", "Enter")
    wait_for(lambda: _attr(page, "col-done-fold", "aria-expanded") == "false", "Done folded again")


def test_focus_is_never_hidden(board_at, seeded):
    seeded(tasks=120)
    page, _ = board_at(tasks=120)
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "the board")

    bad = []

    def placed():
        """The focused element lies inside the window and never under the header: its box is in
        the window, and either inside the header itself or below it."""
        return _js(
            page,
            "((el) => { if (!el || el === document.body) return 'body';"
            " const box = el.getBoundingClientRect();"
            " const head = document.getElementById('app-header').getBoundingClientRect();"
            " const inside = box.top >= 0 && box.left >= 0 && box.bottom <= window.innerHeight"
            " && box.right <= window.innerWidth;"
            " const clear = document.getElementById('app-header').contains(el) || box.top >= head.bottom - 1;"
            " return inside && clear ? '' : JSON.stringify({ id: el.id, top: box.top, bottom: box.bottom,"
            " left: box.left, right: box.right, head: head.bottom, h: window.innerHeight }); })"
            "(document.activeElement)",
        )

    for _ in range(200):
        page("press", "Tab")
        where = placed()
        if where == "body":
            break
        if where:
            bad.append(where)
            break
    assert not bad, f"a focused control was hidden or under the header: {bad[0]}"
