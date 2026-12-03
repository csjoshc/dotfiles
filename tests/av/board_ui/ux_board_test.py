"""The Board view's use on a long board at a desktop's 1280x800, in a real Chrome: an empty column is a
slim rail, a card's id is whole, its summary opens beside it and never over the next card of its
column, the relation bar keeps a slot of its own under the view, a drawer that closes takes the
selection with it, and idle epics start folded to their band. The seeded board and the page come from
this directory's conftest.
"""


import pytest
from board_ui_support import (
    box as _box,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from browser_support import wait_for


@pytest.fixture()
def seeded(read_only_seeded):
    return read_only_seeded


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
