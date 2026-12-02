"""The Board view's columns, cards, lanes, summary, selection and quick-add in a real Chrome driven
by agent-browser: each check of the ticket's acceptance table on the seeded board. A starting state
is reached through the address or an id of the frame, never through a control another ticket draws.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json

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
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])

COL_ID = {
    "todo": "col-todo",
    "working": "col-working",
    "needs_you": "col-needs-you",
    "in_review": "col-in-review",
    "done": "col-done",
}
HEADS = [f"{col}-head" for col in COL_ID.values()]


def _card_in(page, card: str, column: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(card)})?.closest('.col')?.dataset.col") == column


def _card_column(page, view: dict, unfolded: bool = True) -> bool:
    """Whether the task's card sits in its column. Done is folded by default: only while `unfolded`
    does a close inside the week draw a card, and an older close never does."""
    if view["column"] == "done" and (not unfolded or not board_seed.recent(view)):
        return not _in_page(page, f"card-{view['short']}")
    return _card_in(page, f"card-{view['short']}", view["column"])


def test_five_columns_of_minimal_cards(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board to load")
    page("click", "#col-done-fold")
    wait_for(
        lambda: not _js(page, "document.getElementById('col-done').classList.contains('folded')"), "Done to unfold"
    )
    heads = _js(page, "[...document.querySelectorAll('.col-head')].map((el) => el.id)")
    assert heads == HEADS
    assert _js(page, "[...document.querySelectorAll('.col')].map((el) => el.id)") == [*COL_ID.values()]
    for view in _tasks():
        card = f"card-{view['short']}"
        assert _card_column(page, view), view["id"]
        if view["column"] == "done" and not board_seed.recent(view):
            continue
        # The title on top, the id first of the marks under it.
        title = _js(page, f"document.querySelector('#{card} .card-title').textContent")
        mark = _js(page, f"document.querySelector('#{card} .card-meta .card-id').textContent")
        assert (title, mark) == (view["title"], view["id"])
