"""The board's own keys in a real Chrome driven by agent-browser: /, n, j/k and the arrows, Enter,
Esc, 1/2/3, ?, and Cmd or Ctrl with +/-/0 — every press from one table, listed by the help overlay.
The keys leave fields alone but Esc, which leaves the field first; they answer nothing while a
dialog is open but Esc; and they never take c, which is av's comment key on every page, or a press
with a modifier, which is the browser's.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json

import pytest
from avlib.acp import supervisor
from avlib.act import hooks
from avlib.routes import board_stream
from board_ui_support import attr_of as _attr
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import store_state as _state
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])
    supervisor.listen(board_stream.activity)
    yield
    supervisor.listen(None)


def _focused(page) -> str:
    """The focused element's id, or its tag when it has none."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def _focus_id(page, element_id: str) -> bool:
    return _js(page, f"document.activeElement?.id === {json.dumps(element_id)}")


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _board_up(page) -> None:
    """The board's own DOM drawn before the first press: a press while the page still loads reaches
    nothing and the focus may never enter it."""
    wait_for(lambda: _in_page(page, "filter-input"), "the board")


def _shown_order(page) -> list[str]:
    """The element ids of the cards as the view draws them, in order."""
    return _js(page, "[...document.querySelectorAll('.card')].map((el) => el.id)")


def _selected_id(page) -> str:
    """The element id of the selected card ("" while the board selects nothing)."""
    return _js(page, "document.querySelector('.card.selected')?.id ?? ''")


def _picking(page) -> bool:
    """Whether av's comment mode is on: the shell's toggle is in the board's own document."""
    return _js(page, "document.getElementById('av-pick')?.getAttribute('aria-pressed')") == "true"


def test_slash_focuses_the_filter(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    assert _focused(page) == "BODY"
    page("press", "/")
    assert _focus_id(page, "filter-input"), _focused(page)


def test_slash_types_no_slash(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "/")
    assert _focus_id(page, "filter-input"), _focused(page)
    assert _js(page, "document.getElementById('filter-input').value") == ""



def test_j_and_enter_open_the_second_task(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    wait_for(lambda: len(_shown_order(page)) >= 2, "two cards")
    second = _shown_order(page)[1]
    page("press", "j")
    page("press", "j")
    assert _selected_id(page) == second, (_selected_id(page), second)
    page("press", "Enter")
    short = second.removeprefix("card-")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), "the second task's drawer")



def test_enter_in_the_filter_opens_the_one_task_it_leaves(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("ready"))
    page("press", "/")
    page("keyboard", "type", view["id"])
    page("press", "Enter")
    wait_for(lambda: _in_page(page, f"drawer-{view['short']}"), "the one task's drawer")


def test_enter_in_the_filter_opens_a_named_task_even_when_filtered_out(board_at, seeded):
    seed = seeded()
    page, _ = board_at("state=done")
    _board_up(page)
    view = _view(seed.task("ready"))
    assert not _in_page(page, f"card-{view['short']}"), "the ready task is in the Done filter"
    page("press", "/")
    page("keyboard", "type", view["id"])
    page("press", "Enter")
    wait_for(lambda: _in_page(page, f"drawer-{view['short']}"), "the named task's drawer")


def test_esc_closes_the_topmost_thing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("ready"))
    short = view["short"]
    drawer = f"drawer-{short}"
    page("click", f"#card-{short}")
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page("click", f"#{drawer}-action-cancel")
    wait_for(lambda: _in_page(page, "confirm-cancel"), "the dialog")

    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "confirm-cancel"), "the dialog to close")
    assert _in_page(page, drawer), "Esc closed the drawer with the dialog"

    # The focus is the Cancel button's again, and its tip is a layer of its own: the first Esc lets
    # the tip go, the next lets the drawer.
    tip = f"{drawer}-action-cancel-tip"
    if wait_for(lambda: _in_page(page, tip), "the button's tip", seconds=3, fail=False):
        page("press", "Escape")
        wait_for(lambda: not _in_page(page, tip), "the tip to hide")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, drawer), "the drawer to close")
    # A drawer that closes takes the selection with it.
    assert _state(page, "state.selected") is None, "the selection outlived the drawer"



def test_number_keys_switch_views_and_n_creates(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    for key, view, marker in [("2", "list", "list-table"), ("3", "graph", "graph-svg"), ("1", "board", "filter-bar")]:
        page("press", key)
        wait_for(lambda m=marker: _in_page(page, m), f"the {view} view")
        assert _state(page, "state.view") == view
    page("press", "n")
    wait_for(lambda: _in_page(page, "new-task-dialog"), "the New task dialog")



def test_cmd_plus_zooms_the_text_not_the_page(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    before = _js(page, "devicePixelRatio")
    page("press", "Meta+=")
    wait_for(lambda: _state(page, "state.zoom") == 110, "the zoom to move")
    assert _js(page, "devicePixelRatio") == before, "the page zoomed too"
    page("press", "Meta+0")
    wait_for(lambda: _state(page, "state.zoom") == 100, "the zoom to reset")



def test_help_lists_every_key(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "?")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay")
    rows = _js(page, "[...document.querySelectorAll('#help-overlay .help-row')].map((el) => el.textContent)")
    assert len(rows) >= 10, rows
    said = "\n".join(rows)
    for key in ("/", "n", "j", "k", "Enter", "Esc", "1", "2", "3", "?"):
        assert key in said, f"{key} is not in the help: {rows}"



def test_c_is_still_avs_comment_key(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    assert not _picking(page)
    page("press", "c")
    wait_for(lambda: _picking(page), "av's comment mode")
    page("press", "c")
    wait_for(lambda: not _picking(page), "comment mode to leave")



def test_keys_are_inert_while_typing(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "/")
    page("keyboard", "type", "jn")
    assert _js(page, "document.getElementById('filter-input').value") == "jn"
    assert _state(page, "state.selected") is None
    assert not _in_page(page, "new-task-dialog")



def test_esc_first_leaves_the_field(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "j")
    assert _selected_id(page), "nothing selected"
    page("click", "#filter-input")
    page("keyboard", "type", "the board")
    page("press", "Escape")
    assert not _focus_id(page, "filter-input"), "the field still holds the focus"
    assert _focused(page) == "BODY", _focused(page)
    assert _js(page, "document.getElementById('filter-input').value") == "the board"
    assert _selected_id(page), "Esc in the field cleared the selection"
    page("press", "Escape")
    wait_for(lambda: _state(page, "state.selected") is None, "the second Esc to clear the selection")



def test_modified_keys_are_left_to_the_browser(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    for chord in ("Control+j", "Alt+n", "Meta+1"):
        page("press", chord)
    assert _state(page, "state.selected") is None
    assert _state(page, "state.view") == "board"
    assert _state(page, "state.dialog") is None



def test_keys_do_nothing_under_a_dialog(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "n")
    wait_for(lambda: _in_page(page, "new-task-dialog"), "the dialog")
    for key in ("n", "j", "2"):
        page("press", key)
    assert _in_page(page, "new-task-dialog"), "the dialog went"
    assert _state(page, "state.selected") is None
    assert _state(page, "state.view") == "board"



def test_moving_keeps_the_selection_in_view(board_at, seeded):
    seeded(tasks=80)
    page, _ = board_at(tasks=80)
    _board_up(page)
    page("set", "viewport", "1600", "600")
    # Done unfolds, so every task the order steps through is drawn: folded, its cards are not.
    fold = wait_for(lambda: _js(page, "document.querySelector('.col-fold')?.id ?? ''"), "the board to load")
    if fold:
        page("click", f"#{fold}")
        wait_for(lambda: _attr(page, fold, "aria-expanded") == "true", "Done to unfold")

    def in_view() -> bool:
        return _js(
            page,
            "(() => { const el = document.querySelector('.card.selected'); if (!el) return false;"
            " const at = el.getBoundingClientRect();"
            " return at.top >= 0 && at.bottom <= window.innerHeight; })()",
        )

    last = _shown_order(page)[-1]
    for _ in range(len(_shown_order(page)) + 1):
        if _selected_id(page) == last:
            break
        page("press", "j")
    assert _selected_id(page) == last, (_selected_id(page), last)
    wait_for(in_view, "the selected card to be scrolled into view")
    page("press", "j")
    assert _selected_id(page) == last, "j moved past the last card"



def test_j_moves_an_open_drawer(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    wait_for(lambda: len(_shown_order(page)) >= 2, "two cards")
    first, second = _shown_order(page)[:2]
    page("click", f"#{first}")
    wait_for(lambda: _in_page(page, f"drawer-{first.removeprefix('card-')}"), "the drawer")
    page("press", "j")
    short = second.removeprefix("card-")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), "the drawer on the next task")
    assert _state(page, "state.drawer.uid") == _state(page, "state.selected")



def test_j_with_nothing_selected_picks_the_first(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    wait_for(lambda: _shown_order(page), "a card")
    page("press", "j")
    assert _selected_id(page) == _shown_order(page)[0], _selected_id(page)



def test_the_keys_tool_opens_the_help(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("click", "#av-help")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay")
    rows = _js(page, "document.querySelectorAll('#help-overlay .help-row').length")
    assert rows >= 10, rows



def test_help_names_avs_comment_key(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    page("press", "?")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay")
    keys = _js(page, "[...document.querySelectorAll('#help-overlay kbd')].map((el) => el.textContent)")
    assert "c" in keys, keys
    said = _js(page, "document.getElementById('help-overlay').textContent")
    assert "comment" in said.lower(), said



def test_help_closes_and_returns_focus(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    assert _focused(page) == "BODY"
    page("press", "?")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "help-overlay"), "Esc to close the help")
    assert _focused(page) == "BODY", _focused(page)
    page("press", "?")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help overlay again")
    page("press", "?")
    wait_for(lambda: not _in_page(page, "help-overlay"), "? to close the help")
    assert _focused(page) == "BODY", _focused(page)



def test_esc_leaves_comment_mode_first(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _board_up(page)
    view = _view(seed.task("ready"))
    drawer = f"drawer-{view['short']}"
    page("click", f"#card-{view['short']}")
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    page("press", "c")
    wait_for(lambda: _picking(page), "comment mode")
    page("press", "Escape")
    wait_for(lambda: not _picking(page), "comment mode to leave")
    assert _in_page(page, drawer), "Esc closed the drawer while it left comment mode"
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, drawer), "the next Esc to close the drawer")



def test_a_whole_flow_from_the_keyboard(board_at, seeded):
    seeded()
    page, _ = board_at()
    _board_up(page)
    title = "Name the board's keys"
    page("press", "n")
    wait_for(lambda: _in_page(page, "new-task-dialog"), "the New task dialog")
    # The plan the dialog reads for the repo lands after the popup does, as in the keyboard journey.
    wait_for(
        lambda: _js(page, "document.querySelectorAll('#new-task-agent option').length > 0"),
        "the repo's plan in the dialog",
    )
    page("click", "#new-task-title")
    page("keyboard", "type", title)
    page("press", "Enter")
    # Create lands in place now (the landed message stays until Done), so Enter again takes the
    # focused Done and closes; the old close-on-create expectation predates the landed line.
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed line")
    page("press", "Enter")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")

    page("press", "/")
    page("keyboard", "type", title)
    page("press", "Escape")
    found = wait_for(lambda: _shown_order(page), "the new task's card")
    assert len(found) == 1, found
    page("press", "j")
    assert _selected_id(page) == found[0], (_selected_id(page), found)
    page("press", "Enter")
    short = found[0].removeprefix("card-")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), "the new task's drawer")

