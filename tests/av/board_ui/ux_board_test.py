"""The Board view's use on a long board at a desktop's 1280x800, in a real Chrome: an empty column is a
slim rail, a card's id is whole, its summary opens beside it and never over the next card of its
column, the relation bar keeps a slot of its own under the view, a drawer that closes takes the
selection with it, and idle epics start folded to their band. The seeded board and the page come from
this directory's conftest.
"""

import json

from avlib import views
from avlib.board import joined
from browser_support import wait_for


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _box(page, selector: str) -> dict:
    box = _js(
        page,
        f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (!el) return null;"
        " const b = el.getBoundingClientRect();"
        " return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height }; })()",
    )
    assert box is not None, f"{selector} is not drawn"
    return box


def _view(seed, state: str) -> dict:
    bead = seed.task(state, 0)
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _desktop(page) -> None:
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelector('[id$=\"col-todo\"]') !== null"), "the board")


def _open(page, short: str) -> None:
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), f"drawer-{short}")


def test_a_column_with_no_card_is_a_slim_rail_and_the_others_take_its_width(board_at):
    page, _ = board_at()
    _desktop(page)
    # Done is folded and nothing of a selection shows through it: it draws no card.
    assert _js(page, "document.getElementById('col-done-head').classList.contains('rail')")
    assert _box(page, "#col-done")["width"] <= 48
    wide = [
        col for col in ("col-todo", "col-working", "col-needs-you", "col-in-review")
        if not _js(page, f"document.getElementById('{col}-head').classList.contains('rail')")
    ]
    assert wide, "every column is a rail"
    for col in wide:
        assert _box(page, f"#{col}")["width"] >= 219, col
    # The rail says what it is: its name, its count and its tip.
    head = _js(page, "document.getElementById('col-done-head').textContent")
    assert head.startswith("Done"), head
    assert _js(page, "document.getElementById('col-done-head').getAttribute('aria-description')")


def test_a_card_shows_its_id_whole_on_one_line(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _desktop(page)
    short = _view(seed, "waiting")["short"]
    wait_for(lambda: _in_page(page, f"card-{short}"), "the card")
    fits = _js(
        page,
        f"(() => {{ const el = document.querySelector('#card-{short} .card-id');"
        " return [el.scrollWidth <= el.clientWidth, getComputedStyle(el).whiteSpace]; })()",
    )
    assert fits == [True, "nowrap"], fits


def test_the_summary_opens_beside_its_card_and_never_over_the_next_one(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _desktop(page)
    short = _view(seed, "ready")["short"]
    wait_for(lambda: _in_page(page, f"card-{short}"), "the card")
    page("hover", f"#card-{short}")
    wait_for(lambda: _in_page(page, f"summary-{short}"), "the summary")
    card, summary = _box(page, f"#card-{short}"), _box(page, f"#summary-{short}")
    beside = summary["left"] >= card["right"] - 1 or summary["right"] <= card["left"] + 1
    assert beside, (card, summary)
    # No card of the card's own column lies under it.
    covered = _js(
        page,
        f"(() => {{ const own = document.getElementById('card-{short}'); const s = document.getElementById('summary-{short}').getBoundingClientRect();"
        " return [...own.parentElement.querySelectorAll('.card')].filter((c) => c !== own).some((c) => {"
        " const b = c.getBoundingClientRect(); return b.left < s.right && s.left < b.right && b.top < s.bottom && s.top < b.bottom; }); })()",
    )
    assert not covered


def test_the_relation_bar_keeps_its_own_slot_under_the_view(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _desktop(page)
    _open(page, _view(seed, "ready")["short"])
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    bar, view = _box(page, "#selection-bar"), _box(page, ".board-view")
    assert bar["top"] >= view["bottom"] - 1, (bar, view)
    assert bar["right"] <= _box(page, ".board-drawer")["left"] + 1


def test_a_drawer_that_closes_takes_the_selection_with_it(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _desktop(page)
    short = _view(seed, "ready")["short"]
    _open(page, short)
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"drawer-{short}"), "the drawer to close")
    wait_for(lambda: not _in_page(page, "selection-bar"), "the selection bar to go")
    assert _js(page, "document.querySelectorAll('.card[aria-pressed=\"true\"]').length") == 0
    assert _js(page, "window.__board.getState().selected") is None


def test_an_idle_epic_starts_folded_to_its_band_and_expand_all_opens_it(board_at):
    page, _ = board_at("group=epic")
    _desktop(page)
    wait_for(lambda: _js(page, "document.querySelectorAll('.lane').length") > 1, "the lanes")
    toggle = _js(page, "document.querySelector('.lane:not(#lane-none) .lane-toggle').id")
    lane = toggle.removesuffix("-toggle")
    # The seed's epic holds no task at work in this repo: it is idle.
    assert _js(page, f"document.getElementById('{toggle}').getAttribute('aria-expanded')") == "false"
    assert _box(page, f"#{lane}")["height"] <= 48
    assert _js(page, f"document.getElementById('{lane}-head').textContent").count("open") == 1
    page("click", "#lanes-fold")
    wait_for(lambda: _js(page, f"document.getElementById('{toggle}').getAttribute('aria-expanded')") == "true", "the lane to open")


def test_a_search_draws_its_match_in_an_idle_epic(board_at, seeded):
    """By epic, a search opens the lanes that hold a match: the seed's idle epic starts folded, and a
    search for its waiting child draws that card, not a folded band. Clearing the search folds it again."""
    seed = seeded()
    page, _ = board_at("group=epic")
    _desktop(page)
    child = _view(seed, "waiting")
    assert child["epic"], child
    card = f"card-{child['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    assert not _js(page, f"document.getElementById('{card}').checkVisibility()"), "the idle epic did not start folded"
    page("fill", "#filter-input", child["title"])
    wait_for(lambda: _js(page, f"document.getElementById('{card}')?.checkVisibility() ?? false"), "the match to be drawn")
    page("click", "#filter-clear")
    wait_for(lambda: _js(page, "window.__board.getState().query") == "", "the search to clear")
    wait_for(lambda: not _js(page, f"document.getElementById('{card}').checkVisibility()"), "the lane to fold again")
