"""A live change arrives while the user is busy, in a real Chrome driven by agent-browser: text half
typed in the filter, in Reply, in New task and in quick-add; the board and the List scrolled; a
summary, a select, a dialog and the attention panel open; a selection; words selected in the drawer.
Each is as it was once the change shows, and a burst of fifty changes lands whole.
The user's part is real keystrokes, clicks and a pointer; the change is never made through the page:
it is the seed's tracker (a title, a close, a new task) or its fake agent (a turn that ends, a tool
call renamed, a message), published as the server publishes its own looks at a board.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act, views
from avlib.act import refresher
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for


class Gap(AssertionError):
    """A check of something the plan names and the board does not do yet. The test that holds one is
    marked as an expected failure for this error alone, so every other check of it still fails it."""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def posts():
    """How many posts the page made to each route of the board: `routes()`. A live change posts
    nothing, and neither does what it leaves alone."""
    seen: list[str] = []
    routes = {route: answer for route, answer in shell._POSTS.items() if route != "/theme"}

    def recorded(route):
        def answer(row, body):
            seen.append(route)
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(routes=lambda: dict(Counter(seen)))
    finally:
        shell._POSTS.update(routes)


# Reading the page.


def _mark(page, selector: str) -> None:
    """Leave a mark on the element as it is drawn now: an element drawn anew in its place has none."""
    _js(page, f"document.querySelector({json.dumps(selector)}).avKept = 'marked'; 1")


def _field(page, selector: str) -> dict:
    """What a text field holds for the person typing in it: its text, its caret, whether it has the
    focus, and whether its element is still the one typed in."""
    return _js(
        page,
        f"""((el) => el && {{ text: el.value, caret: [el.selectionStart, el.selectionEnd],
          focused: document.activeElement === el, same: el.avKept === "marked" }})(
          document.querySelector({json.dumps(selector)}))""",
    )


def _types(page, selector: str, text: str, back: int) -> dict:
    """Click a text field, type `text` with real keystrokes and step the caret `back` characters to
    the left, inside the text. Answers what the field then holds, which is as typed."""
    page("click", selector)
    page("keyboard", "type", text)
    for _ in range(back):
        page("press", "ArrowLeft")
    _mark(page, selector)
    held, caret = _field(page, selector), len(text) - back
    assert held == {"text": text, "caret": [caret, caret], "focused": True, "same": True}, held
    return held


# The seed, and the changes that reach the page live.


def _views() -> dict[str, dict]:
    """Every task's view by its bead, as the board's API answers them now."""
    return {view["id"]: view for view in views.snapshot(joined.gather())["tasks"]}


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return _views()[bead]


def _beads(repo) -> list[str]:
    """The repo's beads in the order its tracker made them."""
    return list(repo.tracker.bd.beads)


def _looks(repo) -> None:
    """Have the server look at the repo's board again and publish what changed, as it does when an
    agent or a watcher tells it the board moved: one look at a time, behind any that still runs."""
    refresher.changed(repo.project)


# Driving the page.


def _board(board_at, fragment: str = "", **seed):
    """Open the board in a window wide enough for five columns beside a drawer, once it has
    loaded: the page."""
    page, _ = board_at(fragment, **seed)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "window.__board ? window.__board.getState().tasks.length > 0 : false"), "the board")
    return page


# Text half typed.


def test_typing_in_the_filter_survives_a_change(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=6)
    repo = seed.repos[0]
    changed = _view(_beads(repo)[2])
    page = _board(board_at)
    # Half of "task", which every title holds: every card stays, and the caret is inside the text.
    before = _types(page, "#filter-input", "tas", back=1)
    wait_for(lambda: "q=tas" in page("get", "url")["url"], "the filter text to reach the address")
    address = page("get", "url")["url"]

    repo.tracker.bd.beads[changed["id"]]["title"] = "Seed task three"
    _looks(repo)
    wait_for(lambda: "Seed task three" in _text(page, f"card-{changed['short']}"), "the card to show its new title")
    assert _field(page, "#filter-input") == before
    assert page("get", "url")["url"] == address and posts.routes() == {}
    # The next letter lands where the caret was left.
    page("keyboard", "type", "x")
    assert _field(page, "#filter-input")["text"] == "taxs"
