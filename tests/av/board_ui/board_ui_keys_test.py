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
from avlib import acp, act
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
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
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
