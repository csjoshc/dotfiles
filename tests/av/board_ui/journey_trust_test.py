"""What the board promises about the whole page, in a real Chrome driven by agent-browser: looking runs
nothing, an address alone answers nothing, a bead's or an agent's text never runs as markup, every
press that changes something says what first, a refusal shows once and in one place, only the
permission card allows, a link out cannot reach back, an expired passkey merges nothing, and nothing
private is kept in the address or in the browser's storage.
Every post the page makes is recorded at the server, by route; the agents are the seed's fakes, gh is
the seed's host in memory and the passkey is the recorded fixtures'. The seeded board and the page come
from this directory's conftest; agent-browser and the runtime's packages or the file skips.
"""

import http.client
import json
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act, core, passkey, pulls, views
from avlib.board import joined
from avlib.routes import board_api, board_stream, shell
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    store_state as _store,
)
from browser_support import make_fixtures, wait_for

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# The routes whose post changes something outside the page. The plan routes only read.
CHANGES = ("/act", "/merge", "/create", "/reply", "/register", "/ticket", "/diff")
# Text that sets a flag on the window if any part of it runs: a script tag and an image whose
# error handler fires on its broken source.
HOSTILE = '<img src=x onerror="window.avRan=1"><script>window.avRan=1</script>'
# The passkey window and every window a link opens, kept from opening: each is recorded with its
# address and the features it was asked with, and is open until the test closes it.
WINDOWS = (
    "window.opened = []; window.open = (address, target, features) => { const win = { address,"
    " target: String(target ?? ''), features: String(features ?? ''), closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)
# A stand-in for the browser's Notification API, registered as a page init script so it is in place
# before the board's own scripts run: a recorder whose permission is granted.
NOTIFICATIONS = """(() => {
  const shown = (window.__notifications = []);
  window.Notification = class {
    static permission = "granted";
    static requestPermission() { return Promise.resolve("granted"); }
    constructor(title, options = {}) {
      shown.push(Object.assign(this, { title: String(title), body: String(options.body ?? ""),
                                       tag: String(options.tag ?? ""), closed: false, onclick: null }));
    }
    close() { this.closed = true; }
  };
})();"""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def posts():
    """Every post the page makes to a route of the board, in order. `made(route)` is that route's
    bodies, `routes()` how many posts each route took, and `refuse(route, said)` has the route
    refuse in those words until `allow(route)`."""
    seen: list[tuple[str, dict]] = []
    refused: dict[str, str] = {}
    tables = (shell._POSTS, board_api.POSTS)
    kept = [dict(table) for table in tables]

    def recorded(route, answer):
        def answered(row, body):
            seen.append((route, body))
            if route in refused:
                raise core.Refused(refused[route])
            return answer(row, body)

        return answered

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    for table in tables:
        table.update({route: recorded(route, answer) for route, answer in table.items() if route != "/theme"})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route],
            routes=lambda: dict(Counter(at for at, _ in seen)),
            changed=lambda: [(at, body) for at, body in seen if at in CHANGES],
            refuse=refused.__setitem__,
            allow=refused.pop,
        )
    finally:
        for table, was in zip(tables, kept, strict=True):
            table.clear()
            table.update(was)


@pytest.fixture()
def gh(seeded, monkeypatch):
    """gh's view of one pull request, answered from the seed's host in memory: open and mergeable into
    main at HEAD."""
    seed = seeded()

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)


# Reading the page.


def _state_of(page, uid: str) -> str:
    return _store(page, f"state.tasks.find((task) => task.uid === {json.dumps(uid)})?.state ?? ''")


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _times_shown(page, words: str) -> int:
    """How many elements of the page show `words` as their own text: the innermost holding them."""
    return _js(
        page,
        f"""(() => {{
          const words = {json.dumps(words)};
          const holds = [...document.querySelectorAll('body *')].filter((el) => el.textContent.includes(words));
          return holds.filter((el) => ![...el.children].some((child) => child.textContent.includes(words))).length;
        }})()""",
    )


def _ran(page) -> bool:
    """Whether any of the hostile text ran, or left an element the browser could run."""
    return _js(
        page,
        "window.avRan === 1 || document.querySelector('[onerror]') !== null"
        " || [...document.scripts].some((s) => s.textContent.includes('avRan'))",
    )


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _owner() -> None:
    """Register the owner's passkey, the fixtures' test key."""
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def _merges(seed) -> list[list[str]]:
    """The merge calls that reached the seed's gh."""
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


def _windows(page) -> list[dict]:
    return _js(
        page, "(window.opened ?? []).map((w) => ({ address: w.address, target: w.target, features: w.features }))"
    )


def _answer_window(page, ticket: str) -> int:
    """Post the owner's assertion for `ticket` as the passkey window posts it, from its own origin on
    the shell port: the status the server answered."""
    host = f"localhost:{core.page_port()}"
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {
        "Host": host,
        "Content-Type": "application/json",
        "Origin": f"http://{host}",
        "Sec-Fetch-Site": "same-origin",
    }
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    status = conn.getresponse().status
    conn.close()
    return status


# Driving the page.


def _board(board_at, fragment: str = ""):
    """Open the board wide enough for its columns beside a drawer: the page, once the board is drawn."""
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
    return page


def _leave(page) -> None:
    page("mouse", "move", "1", "1")


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    wait_for(lambda: _in_page(page, f"card-{short}"), f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-head"), f"{drawer} to open")
    _leave(page)
    return drawer


def _hover(page, short: str) -> None:
    page("scrollintoview", f"#card-{short}")
    page("hover", f"#card-{short}")
    wait_for(lambda: _in_page(page, f"summary-{short}"), f"the summary of card-{short}")


def _dialog_closes(page, opener: str, dialog: str, close: str) -> None:
    """Open a dialog with its opener and close it with the button that runs nothing."""
    page("click", f"#{opener}")
    wait_for(lambda: _in_page(page, close), f"{dialog} to open")
    page("click", f"#{close}")
    wait_for(lambda: not _in_page(page, dialog), f"{dialog} to close")


# Looking runs nothing.


def test_looking_runs_nothing(board_at, seeded, posts, gh):
    seed = seeded()
    ready, working, review = (
        _view(seed.task(state, repo)) for state, repo in (("ready", 0), ("working", 0), ("in_review", 1))
    )
    page = _board(board_at)

    # Hover and focus: each opens a summary.
    for view in (ready, working, review):
        _hover(page, view["short"])
    _leave(page)
    page("focus", f"#card-{working['short']}")
    page("focus", "#filter-input")
    # A right click and a drag of a card across the columns.
    box = _js(
        page,
        f"(() => {{ const r = document.getElementById('card-{ready['short']}').getBoundingClientRect(); return [r.x + 10, r.y + 10]; }})()",
    )
    # A point on the page as whole pixels: agent-browser's mouse takes no fraction of one.
    page("mouse", "move", str(round(box[0])), str(round(box[1])))
    page("mouse", "down", "right")
    page("mouse", "up", "right")
    target = _js(
        page,
        "(() => { const r = document.querySelector('.col[data-col=in_review]').getBoundingClientRect(); return [r.x + 20, r.y + 40]; })()",
    )
    page("mouse", "down")
    page("mouse", "move", str(round(target[0])), str(round(target[1])))
    page("mouse", "up")
    _leave(page)

    # Select and open, then each view, then a filter and the text.
    drawer = _open(page, review["short"])
    for switch in (
        "view-switch-list",
        "view-switch-graph",
        "view-switch-board",
        "group-switch-epic",
        "group-switch-none",
    ):
        page("click", f"#{switch}")
    page("fill", "#filter-input", "board")
    page("fill", "#filter-input", "")
    page("click", "#filter-state")
    wait_for(lambda: _in_page(page, "filter-state-menu"), "the state filter's menu")
    page("press", "Escape")

    # Each dialog, opened and dismissed with the choice that runs nothing.
    _js(page, WINDOWS)
    _dialog_closes(page, f"{drawer}-action-merge", "confirm-merge", "confirm-merge-keep")
    _dialog_closes(page, f"{drawer}-action-cancel", "confirm-cancel", "confirm-cancel-keep")
    _dialog_closes(page, "header-new-task", "new-task-dialog", "new-task-cancel")
    page("click", "#av-help")
    wait_for(lambda: _in_page(page, "help-overlay"), "the help")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "help-overlay"), "the help to close")
    page("click", "#header-attention")
    wait_for(
        lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"),
        "the attention panel",
    )
    page("press", "Escape")
    wait_for(
        lambda: not _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"),
        "the panel to close",
    )

    # The last look: the Ready task's drawer reads its start plan, a read that does arrive.
    before = len(posts.made("/start-plan"))
    _open(page, ready["short"])
    wait_for(lambda: len(posts.made("/start-plan")) > before, "the Ready task's start plan to be read")
    assert posts.changed() == [], posts.routes()
    assert _merges(seed) == []
    assert [_state_of(page, view["uid"]) for view in (ready, working, review)] == ["ready", "working", "in_review"]
def _hostile_turn(fake, process) -> str:
    """A turn whose words and permission request are the hostile text, held until cancelled."""
    fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": HOSTILE}})
    fake._request(process)
    return fake.held()
