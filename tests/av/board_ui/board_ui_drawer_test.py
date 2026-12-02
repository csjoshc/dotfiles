"""Browser tests for the board's task drawer (the ``board`` fixture from ``conftest``).

The drawer shows one task beside the board: the board keeps its filter, its scroll and its
selection, so the view's ids stay stable between checks (each test holds its own browser).
"""

import threading

import pytest
from avlib.routes import shell
from board_ui_support import (
    in_page as _there,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _fragment(page):
    return _js(page, "location.hash")


def _drawer(page, view):
    """Wait for the task's drawer and hand back its part prefix."""
    root = f"drawer-{view['short']}"
    wait_for(lambda: _there(page, root), f"the {root} drawer to open")
    return root


def test_a_card_opens_the_drawer(board_at):
    page, seed = board_at()
    page("set", "viewport", "1280", "800")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(lambda: f"task={view['uid']}" in _fragment(page), "the address to name the task")
    width = _js(page, f"document.getElementById({root!r}).getBoundingClientRect().width")
    assert width == pytest.approx(1280 * 0.4, abs=2)


@pytest.fixture()
def held_task_json():
    """Hold task.json answers until released; `release()` lets the detail through."""
    release = threading.Event()
    answer = shell._BOARD_GETS["task.json"]

    def slow(handler, signed, row, rest):
        release.wait(30)
        answer(handler, signed, row, rest)

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._BOARD_GETS["task.json"] = slow
    try:
        yield release.set
    finally:
        shell._BOARD_GETS["task.json"] = answer
