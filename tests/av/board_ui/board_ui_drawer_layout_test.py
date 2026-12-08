"""The drawer's presentation and keyboard checks beside a seeded board: its width on a phone, a long
word and a wide table staying inside it, and the moves a modified key or a text field does not make.
The board and the page come from this directory's conftest."""

import json

import pytest
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    refresh_repo as _refresh,
)
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import tasks as _tasks
from board_waits import settled
from browser_support import wait_for


def _drawer(page, view):
    """Wait for the task's drawer and hand back its part prefix."""
    root = f"drawer-{view['short']}"
    wait_for(lambda: _js(page, f"!!document.getElementById({root!r})"), f"the {root} drawer to open")
    return root


def test_the_drawer_is_full_width_on_a_phone(board_at):
    page, seed = board_at()
    page("set", "viewport", "375", "700")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    # The shell keeps its folded panel rail, so the drawer's "full width" is the board's whole row:
    # it covers the view beside it, well past the 40% a wide window gives it.
    width = _js(page, f"document.getElementById({root!r}).getBoundingClientRect().width")
    board = _js(page, "document.querySelector('.board-main').getBoundingClientRect().width")
    assert width == pytest.approx(board, abs=2) and width > 375 * 0.4


def test_arrows_in_a_text_field_move_no_task(board_at):
    page, seed = board_at()
    # A Working task: its drawer has a reply box to type in (a Ready one takes no reply, and draws none).
    view = _view(seed, "working")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    page("focus", f"#{root}-reply textarea")
    page("press", "ArrowDown")
    page("press", "j")
    settled(page)
    assert _state(page, "state.drawer?.uid") == view["uid"]


def test_long_words_and_wide_tables_stay_inside_the_drawer(board_at):
    page, seed = board_at()
    repo = seed.repos[0]
    bead = seed.task("ready")
    word = "unbrokenword" * 17  # over 200 characters with no space to wrap at
    repo.tracker.bd.beads[bead]["title"] = f"A title with {word} in it"
    header = "| " + " | ".join(f"Column {i}" for i in range(12)) + " |"
    divider = "|" + "|".join(" --- " for _ in range(12)) + "|"
    line = "| " + " | ".join(f"cell {i} text" for i in range(12)) + " |"
    repo.tracker.bd.beads[bead]["description"] = "\n".join((header, divider, line, line))
    _refresh(repo)
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    part = f"{root}-description"
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps('#' + part + ' table')})"),
        "the table to render",
    )
    drawer = "document.querySelector('.board-drawer')"
    title = f"document.querySelector({json.dumps('#' + root + '-head .drawer-title')})"
    table = f"document.querySelector({json.dumps('#' + part + ' table')})"
    for width in ("1280", "375"):
        page("set", "viewport", width, "700")
        wait_for(lambda: _js(page, f"{title}.scrollWidth") > 0, "the drawer to settle")
        past = _js(page, f"{drawer}.scrollWidth - {drawer}.clientWidth")
        assert past <= 0, f"at {width} the drawer scrolls sideways by {past}px"
        over = _js(page, f"{title}.scrollWidth - {title}.clientWidth")
        assert over <= 0, f"at {width} the title overflows by {over}px"
        # The table keeps its columns: its own box holds the overflow, so the drawer never has to.
        inside = _js(page, f"{table}.scrollWidth - {table}.clientWidth")
        assert inside > 0, f"at {width} the table does not scroll inside its own box"


def test_modified_arrows_do_not_move_and_esc_returns_to_the_last_card(board_at):
    page, _seed = board_at("state=todo")
    # The column's order: its ready cards, then the waiting ones.
    tasks = sorted((view for view in _tasks() if view["column"] == "todo"), key=lambda view: view["state"] == "waiting")
    first, second, third = tasks[0], tasks[1], tasks[2]
    page("click", f"#card-{first['short']}")
    _drawer(page, first)
    # A move is the plain key alone: a press with a modifier is the browser's, not the drawer's.
    for press in (
        "{key: 'ArrowDown', metaKey: true}",
        "{key: 'ArrowDown', altKey: true}",
        "{key: 'ArrowDown', shiftKey: true}",
        "{key: 'j', ctrlKey: true}",
    ):
        _js(page, f"document.dispatchEvent(new KeyboardEvent('keydown', {press}))")
    settled(page)
    assert _state(page, "state.drawer?.uid") == first["uid"]
    page("press", "ArrowDown")
    _drawer(page, second)
    page("press", "ArrowDown")
    _drawer(page, third)
    page("press", "Escape")
    wait_for(
        lambda: _js(page, f"document.activeElement?.id === {json.dumps('card-' + third['short'])}"),
        "focus to return to the last task's card",
    )
