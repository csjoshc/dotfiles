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

import http.client
import json
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act, core
from avlib.routes import board_stream, shell
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import tasks as _tasks
from browser_support import make_fixtures, wait_for

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# A stand-in for the browser's Notification API, registered as a page init script so it is in place
# before the board's own scripts run: a recorder whose permission is granted.
NOTIFICATIONS = """(() => {
  const shown = (window.__notifications = []);
  window.Notification = class {
    static permission = "granted";
    static requestPermission() { return Promise.resolve("granted"); }
    constructor(title, options = {}) {
      shown.push(Object.assign(this, { title: String(title), tag: String(options.tag ?? ""), closed: false }));
    }
    close() { this.closed = true; }
  };
})();"""
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)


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


def _card(page, short: str) -> tuple | None:
    """Where the task's card sits and the state it carries, as (column, state)."""
    found = _js(
        page,
        f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
    )
    return tuple(found) if found else None


def _chip(page, short: str) -> str:
    return _js(page, f"document.querySelector('#drawer-{short}-head .drawer-chip')?.textContent ?? ''")


def _bar(page, short: str) -> list[list]:
    """The action bar's buttons in order: each one's words, whether filled, and its tip."""
    return _js(
        page,
        f"[...document.querySelectorAll('#drawer-{short}-actions .action-button')].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary',"
        " el.getAttribute('aria-description') ?? ''])",
    )


def _summary(page, short: str) -> dict:
    """Point at the card and answer what its summary shows: label, line and its button's words."""
    page("scrollintoview", f"#card-{short}")
    page("hover", f"#card-{short}")
    wait_for(lambda: _in_page(page, f"summary-{short}"), f"the summary of card-{short}")
    shown = _js(
        page,
        f"""(() => {{ const box = document.getElementById('summary-{short}');
          const said = (name) => box.querySelector(name)?.textContent ?? '';
          const button = box.querySelector('.summary-action');
          return {{ label: said('.summary-label'), line: said('.summary-line'),
                    verb: button ? button.id.split('-action-').pop() : '', words: button?.textContent ?? '' }}; }})()""",
    )
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"summary-{short}"), "the summary to close")
    return shown


def _feed(page, uid: str, **changes) -> dict:
    """Send the task's own view, with `changes`, as the server's live `task` event: the view sent."""
    return _js(
        page,
        f"""(() => {{ const state = window.__board.getState();
          const view = {{ ...state.tasks.find((task) => task.uid === {json.dumps(uid)}), ...{json.dumps(changes)} }};
          window.__board.dispatch({{ type: 'task', payload: {{ task: view }} }}); return view; }})()""",
    )


def _board(board_at, fragment: str = ""):
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
    return page


def _open(page, uid: str, short: str) -> None:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    wait_for(lambda: _in_page(page, f"drawer-{short}-head"), "the drawer")


def _alerting(page, tmp_path) -> None:
    stub = tmp_path / "notifications.js"
    stub.write_text(NOTIFICATIONS)
    page("--init-script", str(stub), "open", "about:blank")


def _notified(page) -> list[str]:
    return _js(page, "window.__notifications.map((n) => n.tag)")


def _count(page) -> str:
    return _js(page, "document.getElementById('header-needs-you')?.dataset.count ?? ''")


def _needs_you(view: dict, line: str) -> dict:
    """What a Needs you view with a reply as its first action carries, from a working one's own."""
    reply = next(each for each in view["actions"] if each["verb"] == "reply")
    others = [each | {"primary": False} for each in view["actions"] if each["verb"] != "reply"]
    return {
        "state": "needs_you",
        "column": "needs_you",
        "label": "Needs you",
        "line": line,
        "primary": "reply",
        "actions": [reply | {"primary": True}, *others],
    }


def _alert_after(page, uid: str, working: dict) -> None:
    """A later change that does raise an alert, waited for: what was not raised before it never will
    be. The task `uid` turns Needs you with the actions of the Working view `working`."""
    _feed(page, uid, **_needs_you(working, "The agent asks which branch to use."))
    wait_for(lambda: uid in _notified(page), "the later alert")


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
def _use_passkey(page) -> None:
    """Answer the passkey window's challenge with the owner's assertion, as the window posts it."""
    address = wait_for(lambda: (_js(page, "window.opened.map((w) => w.address)") or [""])[-1], "the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {
        "Host": host,
        "Content-Type": "application/json",
        "Origin": f"http://{host}",
        "Sec-Fetch-Site": "same-origin",
    }
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")
