"""The drawer's action bar, the permission card and the toasts in a real Chrome driven by
agent-browser: one press of a task's action is one post, it shows while it runs, and a refusal says
why in the server's words. A starting state is reached through the address or an id of the frame.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
import threading
from types import SimpleNamespace

import pytest
from avlib import acp, act
from avlib.routes import board_stream, shell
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


@pytest.fixture()
def posts():
    """What the page posts to the routes an action uses: `made(route)` is each body in order.
    `hold(route)` keeps that route's answers back until `release()`."""
    seen: list[tuple[str, dict]] = []
    held: set[str] = set()
    gate = threading.Event()
    routes = {route: shell._POSTS[route] for route in ("/act", "/diff", "/start-plan")}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            if route in held:
                gate.wait(30)
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route], hold=held.add, release=gate.set
        )
    finally:
        gate.set()
        shell._POSTS.update(routes)


@pytest.fixture()
def heard():
    """An agent's activity entries reach the page as they are made: `server.serve` sets the one
    listener that publishes them, which the listeners this file runs under leave unset."""
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


def _task(page, uid: str, read: str = "task"):
    """The store's view of the task `uid`, or a value read of it: `task` names the view."""
    find = f"state.tasks.find((each) => each.uid === {json.dumps(uid)})"
    return _js(page, f"((state) => ((task) => task && {read})({find}))(window.__board.getState())")


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, bead: str, part: str = ""):
    """Open `bead`'s drawer through the address: the page, the task's view and the drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}" + (f"&part={part}" if part else ""))
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return page, view, drawer


# The bar: one press, one post.


def test_start_takes_one_press(board_at, seeded, posts):
    seed = seeded()
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    picker = f"{drawer}-harness"
    wait_for(lambda: _js(page, f"document.getElementById('{picker}')?.options.length") == 3, "the agents to pick from")
    assert page("get", "value", f"#{picker}")["value"] == "codex"
    page("select", f"#{picker}", "devin")

    page("click", f"#{drawer}-action-start")
    wait_for(lambda: _task(page, view["uid"], "task.state") not in (None, "ready"), "the task to leave Ready")
    assert [(body["verb"], body["harness"]) for body in posts.made("/act")] == [("start", "devin")]
    assert repo.tracker.bd.beads[bead]["status"] == "in_progress"
    assert repo.tracker.bd.beads[bead]["metadata"]["av_harness"] == "devin"
    assert bead in seed.agents, "no agent was started"
    # Start left the bar with the task's state; the focus it held stayed in the bar.
    wait_for(lambda: not _in_page(page, f"{drawer}-action-start"), "Start to leave the bar")
    assert _js(page, "document.activeElement?.className") == "action-bar"
    # Nothing opened on the way: no dialog of the board, and av's panel is still folded.
    assert _js(page, "window.__board.getState().dialog") is None
    assert _js(page, "document.querySelectorAll('[role=dialog]').length") == 0
    assert _js(page, "document.querySelector('#av-panel').getBoundingClientRect().width") < 100


# The permission card.
