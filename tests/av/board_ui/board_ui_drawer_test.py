"""Browser tests for the board's task drawer (the ``board`` fixture from ``conftest``).

The drawer shows one task beside the board: the board keeps its filter, its scroll and its
selection, so the view's ids stay stable between checks (each test holds its own browser).
"""

import json
import threading

import pytest
from avlib import board
from avlib.routes import board_stream, shell
from board_ui_support import (
    in_page as _there,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    rgb as _rgb,
)
from board_ui_support import (
    task_view as _view,
)
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _text(page, element_id):
    return _js(page, f"document.getElementById({element_id!r})?.innerText ?? ''")


def _fragment(page):
    return _js(page, "location.hash")


def _ground(page, selector):
    """The computed colour of `selector`'s text and of the first painted ancestor under it."""
    script = (
        "(() => { const el = document.querySelector(" + json.dumps(selector) + ");"
        " if (!el) return null;"
        " const fg = getComputedStyle(el).color;"
        " let node = el.parentElement, bg = '';"
        " while (node && (!(bg = getComputedStyle(node).backgroundColor) || bg === 'rgba(0, 0, 0, 0)'))"
        "   node = node.parentElement;"
        " return bg ? [fg, bg] : [fg, getComputedStyle(document.body).backgroundColor]; })()"
    )
    found = _js(page, script)
    assert found is not None, f"no element matches {selector}"
    return _rgb(found[0]), _rgb(found[1])


def _drawer(page, view):
    """Wait for the task's drawer and hand back its part prefix."""
    root = f"drawer-{view['short']}"
    wait_for(lambda: _there(page, root), f"the {root} drawer to open")
    return root


def _refresh(repo):
    board.refresh(repo.project)
    board_stream.watched(repo.project)


def _tabs(page):
    return page("tab", "list")["tabs"]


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
def _reject(handler, _signed, _row, _rest):
    handler._reject(500, "the test holds the detail")
