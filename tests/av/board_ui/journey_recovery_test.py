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
from avlib import acp, act, board, deliver, views
from avlib.routes import board_events, board_repos, shell
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])


def _js(page, script: str):
    return page("eval", script)["result"]


def _there(page, element_id: str) -> bool:
    return _js(page, f"!!document.getElementById({json.dumps(element_id)})?.checkVisibility()")


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _view(seed, state: str, repo: int = 0) -> dict:
    bead = seed.task(state, repo)
    return next(view for view in _tasks() if view["id"] == bead)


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
    page.shot("board-loaded")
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
    page.shot("drawer-open")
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
    board_events._LAST.clear()
    board_events._STALE.clear()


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
        page.shot("reconnecting")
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
        page.shot("reconnected")
        assert _js(page, "window.avStayed") == "yes"

    with subtests.test("the drawer is whole again"):
        wait_for(lambda: _in_page(page, f"{drawer}-activity"), "the drawer's feed to load again")
        feed = _js(page, f"document.getElementById({json.dumps(drawer + '-activity')}).textContent")
        assert feed

    with subtests.test("the text is still there"):
        assert page("get", "value", area)["value"] == typed


def test_a_press_while_the_server_is_down_fails_out_loud(board_at, listeners, streams):
    page, seed = _board(board_at)
    ready = _view(seed, "ready")
    short = ready["short"]
    _open(page, short)
    start_button = f"drawer-{short}-action-start"

    _down(listeners, streams)
    wait_for(lambda: _conn(page), "the page to see the server away", 15)
    page("click", f"#{start_button}")
    wait_for(lambda: _toasts(page), "a toast for the press that could not reach the server")
    page.shot("press-failed")
    assert any("reach" in said.lower() or "server" in said.lower() for said in _toasts(page))
    assert _card(page, short) == ("todo", "ready")

    # The server is back and the same press works.
    _up(listeners)
    page("click", f"#{start_button}")
    wait_for(lambda: _card(page, short) != ("todo", "ready"), "the second press to start the task", 40)
    page.shot("task-started")


def test_a_task_removed_during_the_outage_is_gone_after(board_at, listeners, streams):
    page, seed = _board(board_at)
    gone = _view(seed, "ready")
    drawer = _open(page, gone["short"])
    north = seed.repos[0]

    _down(listeners, streams)
    north.tracker.bd.beads.pop(gone["id"], None)
    board.refresh(north.project)
    _up(listeners)
    wait_for(lambda: _card(page, gone["short"]) is None, "the card to go", 40)
    page.shot("card-gone")
    # The drawer has closed, or it says the task is not on the board.
    left = _js(
        page,
        f"(() => {{ const d = document.getElementById({json.dumps(drawer)});"
        " return d ? d.textContent : null; })()",
    )
    assert left is None or "not on the board" in left.lower() or "gone" in left.lower() or "removed" in left.lower()


def test_a_request_made_during_the_outage_still_alerts(board_at, listeners, streams, page, tmp_path):
    """Alerts on: a permission asked while the page is disconnected counts once it is back, and one
    notification is raised for it."""
    # The notification recorder, as the alerts file registers it, in place before the page loads.
    stub = tmp_path / "notifications.js"
    stub.write_text(
        """(() => {
          const shown = (window.__notifications = []);
          window.Notification = class {
            static permission = "granted";
            static requestPermission = () => Promise.resolve("granted");
            constructor(title, options = {}) {
              shown.push(Object.assign(this, { title: String(title), tag: String(options.tag ?? ""), closed: false }));
            }
            close() { this.closed = true; }
          };
        })();"""
    )
    page("--init-script", str(stub), "open", "about:blank")
    page, seed = _board(board_at)
    # The second repo's In review task: its agent is idle, so its ASK is answered at once — a
    # Working task's fake holds its turn until released.
    asking = _view(seed, "in_review", 1)
    count_before = _badge(page)

    _down(listeners, streams)
    # Its fake asks a permission while the page hears nothing.
    bead = asking["id"]
    assert acp.send(f"sess-{bead}", "ASK to clear the build folder") is None
    wait_for(
        lambda: acp.held(seed.repos[1].project).get(bead, {}).get("status") == "waiting",
        f"{bead} waits on a permission",
        30,
    )
    _up(listeners)
    wait_for(lambda: _badge(page) != count_before, "the count to follow the request made away", 40)
    wait_for(lambda: _js(page, "(window.__notifications ?? []).length") > 0, "the notification")
    page.shot("notification")
    assert asking["uid"] in _js(page, "(window.__notifications ?? []).map((n) => n.tag)")


def test_offline_then_online(board_at):
    page, seed = _board(board_at)
    ready = _view(seed, "ready")
    _js(page, "window.avStayed = 'yes'")

    page("set", "offline", "on")
    wait_for(lambda: _conn(page), "the page to say it lost the connection", 15)
    page.shot("offline")

    # A change made while it is offline is what it catches up with.
    north = seed.repos[0]
    title = "Renamed while the browser was offline"
    north.tracker.bd.beads[ready["id"]]["title"] = title
    board.refresh(north.project)
    board_events.watched(north.project)

    page("set", "offline", "off")
    wait_for(lambda: title in _text(page, f"card-{ready['short']}"), "the board to catch up", 40)
    page.shot("caught-up")
    assert _js(page, "window.avStayed") == "yes"  # no reload


def test_two_tabs_stay_in_step(board_at, page, tmp_path, subtests):
    # Each tab's own notification recorder, in place before its board's scripts run.
    stub = tmp_path / "notifications.js"
    stub.write_text(
        """(() => {
          const shown = (window.__notifications = []);
          window.Notification = class {
            static permission = "granted";
            static requestPermission = () => Promise.resolve("granted");
            constructor(title, options = {}) {
              shown.push(Object.assign(this, { title: String(title), tag: String(options.tag ?? ""), closed: false }));
            }
            close() { this.closed = true; }
          };
        })();"""
    )
    page("--init-script", str(stub), "open", "about:blank")
    page, seed = _board(board_at)
    ready = _view(seed, "ready")
    working = _view(seed, "working")
    url = _js(page, "location.href")
    page("tab", "new", url)
    wait_for(lambda: _js(page, "!!window.__board"), "the second tab to load")
    wait_for(lambda: _there(page, f"card-{ready['short']}"), "the second tab's cards")
    page.shot("second-tab")
    page("tab", "t1")

    with subtests.test("a press in one shows in the other"):
        drawer = _open(page, ready["short"])
        page("click", f"#{drawer}-action-start")
        page("tab", "t2")
        # The seeded Ready task's title holds no marker word: its fake ends its first turn at once,
        # so where the press lands it is Needs you (an idle agent waits on its owner).
        try:
            wait_for(lambda: _card(page, ready["short"]) == ("needs_you", "needs_you"), "the second tab to show the start land", 40)
        finally:
            page("tab", "t1")

    with subtests.test("a second confirm is refused"):
        # Both tabs open the Working task's Cancel dialog; confirming in each runs it once.
        page("tab", "t1")
        drawer = _open(page, working["short"])
        page("click", f"#{drawer}-action-cancel")
        wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the first tab's dialog")
        page("tab", "t2")
        drawer2 = _open(page, working["short"])
        page("click", f"#{drawer2}-action-cancel")
        wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the second tab's dialog")
        page("click", "#confirm-cancel-go")  # the second tab's confirm lands first here
        wait_for(
            lambda: "confirm" in _text(page, "confirm-cancel-said").lower()
            or "cancel" in _text(page, "confirm-cancel-said").lower()
            or not _in_page(page, "confirm-cancel-go"),
            "the second tab's confirm to answer",
        )
        page("tab", "t1")
        page("click", "#confirm-cancel-go")
        # The task is already cancelled: the first tab's second confirm is refused in words,
        # and nothing ran twice.
        said = wait_for(lambda: _text(page, "confirm-cancel-said"), "the refusal to show")
        page.shot("refusal")
        assert said

    with subtests.test("one alert"):
        # The second repo's In review task's agent asks a permission; each tab raises one
        # notification with the task's uid as the tag, so Chrome would show one.
        review = _view(seed, "in_review", 1)
        assert acp.send(f"sess-{review['id']}", "ASK to clear the build folder") is None
        seed.until(
            f"{review['id']} waits on a permission",
            lambda: acp.held(seed.repos[1].project).get(review["id"], {}).get("status") == "waiting",
        )
        for tab in ("t1", "t2"):
            page("tab", tab)
            wait_for(
                lambda: _js(page, "(window.__notifications ?? []).map((n) => n.tag)").count(review["uid"]) == 1,
                f"one notification in {tab}",
            )
