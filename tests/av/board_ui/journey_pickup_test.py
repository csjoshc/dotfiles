"""What pickup's agent actions show on the board, in a real Chrome driven by agent-browser: Request
review, a review running or failed, Behind main, a task taken back from a terminal, a turn continued
by itself, a silent turn, a failure kept over a restart, a task a /todo drive holds, a plan epic's
Start and a merge's longer answer. Each arrives as a label or an action of a task's view, and the
board shows it with no change of the client.
A view is fed through the frame's test hook as a live `task` event, built from the seeded task's own
view with only its label, line, column, state, actions and primary changed; the posts are recorded at
the server. The seeded board and the page come from this directory's conftest; agent-browser and the
runtime's packages or the file skips.
"""

import json
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act
from avlib.routes import board_stream, shell
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import tasks as _tasks
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """The look listener `server.serve` adds and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def posts():
    """Every post the page makes to a route of the board: `made(route)` is that route's bodies, and
    `verbs()` the verbs posted to /act."""
    seen: list[tuple[str, dict]] = []
    routes = {route: answer for route, answer in shell._POSTS.items() if route != "/theme"}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route],
            verbs=lambda: [body["verb"] for at, body in seen if at == "/act"],
            routes=lambda: dict(Counter(at for at, _ in seen)),
        )
    finally:
        shell._POSTS.update(routes)


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _bar(page, short: str) -> list[list]:
    """The action bar's buttons in order: each one's words, whether filled, and its tip."""
    return _js(
        page,
        f"[...document.querySelectorAll('#drawer-{short}-actions .action-button')].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary',"
        " el.getAttribute('aria-description') ?? ''])",
    )


def _board(board_at, fragment: str = ""):
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
    return page


def _open(page, uid: str, short: str) -> None:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    wait_for(lambda: _in_page(page, f"drawer-{short}-head"), "the drawer")


def test_request_review_is_one_more_button(board_at, seeded, posts):
    seed = seeded()
    view = _view(seed.task("in_review", 1))
    page = _board(board_at)
    _open(page, view["uid"], view["short"])
    bar = _bar(page, view["short"])
    words = [label for label, _, _ in bar]
    assert "Request review" in words and words.index("Request review") == words.index("View changes") + 1
    _, filled, tip = bar[words.index("Request review")]
    assert not filled and tip and tip != "Request review"
    page("click", f"#drawer-{view['short']}-action-review")
    wait_for(lambda: "review" in posts.verbs(), "the review to be posted")
    assert posts.verbs() == ["review"]
