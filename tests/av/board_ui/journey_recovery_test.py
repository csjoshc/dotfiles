"""Recovery on the assembled board, in a real Chrome driven by agent-browser: a restart ridden out
with a drawer open and text typed, a press into a dead server, a task deleted while the server was
away, a permission asked while it was away, the browser offline and back, and two tabs in step.
The page is driven as a user drives it; the restart is the seed's listeners stopped and started on
the same ports, and what changed meanwhile is written to the seed's tracker while it is down.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import socket

import pytest
from avlib import act, board, deliver
from avlib.routes import board_stream, shell
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    text_of as _text,
)
from board_ui_support import (
    visible as _there,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _badge(page) -> str:
    """What the header's Needs you count reads, "" while it shows none."""
    return _js(page, "document.querySelector('#header-needs-you .tool-count')?.textContent ?? ''")


def _card(page, short: str) -> tuple | None:
    """Where the task's card sits and the state it carries, as (column, state); None while none."""
    found = _js(
        page,
        f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
    )
    return tuple(found) if found else None


def _board(board_at, fragment: str = ""):
    """Open the board in a window wide enough for five columns beside a drawer, and unfold Done."""
    page, seed = board_at(fragment)
    page("set", "viewport", "1600", "900")
    fold = wait_for(lambda: _js(page, "document.querySelector('.col-fold')?.id ?? ''"), "the board to load")
    page("click", f"#{fold}")
    wait_for(lambda: _js(page, f"document.getElementById({json.dumps(fold)})?.getAttribute('aria-expanded')") == "true", "Done to unfold")
    return page, seed


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    wait_for(lambda: _there(page, f"card-{short}"), f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return drawer


def _conn(page) -> bool:
    """Whether the page says it is reconnecting."""
    return _there(page, "conn-status")


@pytest.fixture()
def streams(monkeypatch):
    """`streams()` cuts every event stream the test's server has open, as the server's process
    ending does."""
    opened: list[socket.socket] = []
    real = shell.Page._sse

    def sse(handler, signed, subject):
        opened.append(handler.connection)
        real(handler, signed, subject)

    monkeypatch.setattr(shell.Page, "_sse", sse)

    def cut() -> None:
        for connection in opened:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # its page closed it first
        opened.clear()
        # No page is subscribed any more; each stream's own loop leaves at its next write.
        with deliver.LOCK:
            deliver.SUBSCRIBERS.clear()

    return cut


def _down(listeners, streams) -> None:
    """Stop the server and end the page's streams, as its process ending does."""
    _start, stop = listeners
    stop()
    streams()
    board_stream._LAST.clear()
    board_stream._STALE.clear()


def _up(listeners) -> None:
    """Start the server again on the same ports and state."""
    start, _stop = listeners
    start()


def test_a_restart_is_ridden_out(board_at, listeners, streams, subtests):
    page, seed = _board(board_at)
    # The Working task's drawer is open with a reply half written: its box is offered, a Ready
    # task's is read-only.
    shown = _view(seed, "working")
    drawer = _open(page, shown["short"])
    typed = "Hold this line through the restart"
    area = f"#{drawer}-reply .reply-text"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(area)})"), "the reply box")
    page("fill", area, typed)
    _js(page, "window.avStayed = 'yes'")

    _down(listeners, streams)
    with subtests.test("says it is reconnecting"):
        wait_for(lambda: _conn(page), "the page to say it is reconnecting", 15)
        # What it showed stays: the cards, the drawer and the typed text.
        assert _card(page, shown["short"]) is not None and _in_page(page, drawer)
        assert page("get", "value", area)["value"] == typed

    # While it is down the task changes; the server comes back on another process.
    north = seed.repos[0]
    title = "Renamed while the server was away"
    north.tracker.bd.beads[shown["id"]]["title"] = title
    board.refresh(north.project)
    _up(listeners)

    with subtests.test("catches up"):
        wait_for(lambda: title in _text(page, f"card-{shown['short']}"), "the change to arrive", 40)
        wait_for(lambda: not _conn(page), "the page to say it is back")
        assert _js(page, "window.avStayed") == "yes"

    with subtests.test("the drawer is whole again"):
        wait_for(lambda: _in_page(page, f"{drawer}-activity"), "the drawer's feed to load again")
        feed = _js(page, f"document.getElementById({json.dumps(drawer + '-activity')}).textContent")
        assert feed

    with subtests.test("the text is still there"):
        assert page("get", "value", area)["value"] == typed
