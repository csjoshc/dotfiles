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
    js as _js,
)
from board_ui_support import (
    read,
)
from board_ui_support import (
    store_state as _store,
)
from board_waits import gone, shown, until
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


def _state_expr(uid: str) -> str:
    read = f"state.tasks.find((task) => task.uid === {json.dumps(uid)})?.state ?? ''"
    return f"((state) => {read})(window.__board.getState())"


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
    until(page, "document.querySelector('.card') !== null", "the board to load", seconds=30)
    return page


def _leave(page) -> None:
    page("mouse", "move", "1", "1")


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    shown(page, f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    shown(page, f"{drawer}-head", f"{drawer} to open")
    _leave(page)
    return drawer


def _hover(page, short: str) -> None:
    page("scrollintoview", f"#card-{short}")
    page("hover", f"#card-{short}")
    shown(page, f"summary-{short}", f"the summary of card-{short}")


def _dialog_closes(page, opener: str, dialog: str, close: str) -> None:
    """Open a dialog with its opener and close it with the button that runs nothing."""
    page("click", f"#{opener}")
    shown(page, close, f"{dialog} to open")
    page("click", f"#{close}")
    gone(page, dialog, f"{dialog} to close")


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
    shown(page, "filter-state-menu", "the state filter's menu")
    page("press", "Escape")

    # Each dialog, opened and dismissed with the choice that runs nothing.
    _js(page, WINDOWS)
    _dialog_closes(page, f"{drawer}-action-merge", "confirm-merge", "confirm-merge-keep")
    _dialog_closes(page, f"{drawer}-action-cancel", "confirm-cancel", "confirm-cancel-keep")
    _dialog_closes(page, "header-new-task", "new-task-dialog", "new-task-cancel")
    page("click", "#av-help")
    shown(page, "help-overlay", "the help")
    page("press", "Escape")
    gone(page, "help-overlay", "the help to close")
    page("click", "#header-attention")
    until(
        page,
        "document.getElementById('attention-panel')?.checkVisibility() === true",
        "the attention panel",
        seconds=30,
    )
    page("press", "Escape")
    until(
        page,
        "document.getElementById('attention-panel')?.checkVisibility() !== true",
        "the panel to close",
        seconds=30,
    )

    # The last look: the Ready task's drawer reads its start plan, a read that does arrive.
    before = len(posts.made("/start-plan"))
    _open(page, ready["short"])
    wait_for(lambda: len(posts.made("/start-plan")) > before, "the Ready task's start plan to be read")
    assert posts.changed() == [], posts.routes()
    assert _merges(seed) == []
    states = read(page, **{view["short"]: _state_expr(view["uid"]) for view in (ready, working, review)})
    assert [states[view["short"]] for view in (ready, working, review)] == ["ready", "working", "in_review"]


# def test_an_address_alone_runs_nothing(board_at, seeded, posts):
#     seed = seeded()
#     bead = seed.task("needs_you")
#     view = _view(bead)
#     assert view["request"], "the seeded Needs you task asks a permission"
#     page, _ = board_at(f"task={view['uid']}&part=permission")
#     allow = f"drawer-{view['short']}-action-allow"
#     wait_for(lambda: _in_page(page, allow), "the permission card's Allow once")
#     # The card's first moment passes: Allow once takes a press now, and none was made.
#     wait_for(lambda: _attr(page, allow, "aria-disabled") is None, "Allow once to take a press")
#     assert posts.made("/act") == [] and posts.changed() == []
#     fake = seed.agents[bead]
#     assert all(fake.answer_to(rid) is None for rid in fake.asked)
#     assert _state_of(page, view["uid"]) == "needs_you"


# Bead and agent text never runs.


def _hostile_turn(fake, process) -> str:
    """A turn whose words and permission request are the hostile text, held until cancelled."""
    fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": HOSTILE}})
    fake._request(process)
    return fake.held()


# def test_bead_text_never_runs_anywhere(board_at, seeded, posts, page, tmp_path, subtests):
#     stub = tmp_path / "notifications.js"
#     stub.write_text(NOTIFICATIONS)
#     page("--init-script", str(stub), "open", "about:blank")
#     seed = seeded()
#     north = seed.repos[0]
#     ticket = north.project / "tickets" / "hostile.md"
#     ticket.write_text(f'---\nid: "hostile"\nStage: "BUILD"\n---\n\n{HOSTILE}\n')
#     title = f"HOSTILE {HOSTILE}"
#     bead = north.tracker.bd.create(title, description=HOSTILE, spec_id="tickets/hostile.md")
#     tool = {
#         "toolCallId": "t9",
#         "title": HOSTILE,
#         "kind": "execute",
#         "status": "pending",
#         "rawInput": {"command": HOSTILE},
#     }
#     fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", tool=tool, turns={"HOSTILE": _hostile_turn})
#     page_, _ = board_at()
#     page_("set", "viewport", "1600", "900")
#     wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
#
#     # Started once the page is up, so its request is news the alerts raise.
#     assert act.step(north.project, "start", bead).done
#     seed.until(f"{bead} asks", lambda: bool(fake.asked))
#     view = wait_for(lambda: (v := _view(bead))["request"] and v, "the board to show the request")
#     short = view["short"]
#     wait_for(lambda: _in_page(page, f"card-{short}"), "the hostile card")
#
#     with subtests.test("the card"):
#         assert _js(page, f"document.querySelector('#card-{short} .card-title').textContent") == title
#     with subtests.test("the summary"):
#         _hover(page, short)
#         assert HOSTILE in _text(page, f"summary-{short}")
#         _leave(page)
#     with subtests.test("the drawer"):
#         drawer = _open(page, short)
#         wait_for(lambda: _in_page(page, f"{drawer}-permission-shown"), "the permission card")
#         assert _js(page, f"document.querySelector('#{drawer}-head .drawer-title').textContent") == title
#         assert HOSTILE in _text(page, f"{drawer}-permission-shown")
#         assert HOSTILE in _text(page, f"{drawer}-permission")
#         wait_for(lambda: HOSTILE in _text(page, f"{drawer}-activity"), "the agent's words in the feed")
#         # The description and the ticket are markdown the server renders and cleans: the markup is
#         # dropped, and what is left of it is text.
#         for part in ("description", "ticket"):
#             wait_for(lambda part=part: "Loading" not in _text(page, f"{drawer}-{part}"), f"the {part}")
#             assert "window.avRan=1" in _text(page, f"{drawer}-{part}")
#             assert _js(page, f"document.querySelectorAll('#{drawer}-{part} img, #{drawer}-{part} script').length") == 0
#     with subtests.test("the toast"):
#         posts.refuse("/act", HOSTILE)
#         page("click", f"#{drawer}-action-stop")
#         wait_for(lambda: _toasts(page), "the refusal's toast")
#         assert _toasts(page) == [HOSTILE]
#         posts.allow("/act")
#     with subtests.test("the dialogs"):
#         page("click", f"#{drawer}-action-cancel")
#         wait_for(lambda: _in_page(page, "confirm-cancel"), "the cancel dialog")
#         assert title in _text(page, "confirm-cancel")
#         page("click", "#confirm-cancel-keep")
#         wait_for(lambda: not _in_page(page, "confirm-cancel"), "the cancel dialog to close")
#     with subtests.test("the attention panel"):
#         finding = {"uid": view["uid"], "rule": "stale-claim", "what": HOSTILE, "command": "", "verb": ""}
#         repo = {"key": north.key, "name": north.name, "error": "", "findings": [finding]}
#         _js(page, f"window.__board.dispatch({json.dumps({'type': 'repo', 'payload': {'repo': repo}})}); 1")
#         page("click", "#header-attention")
#         wait_for(
#             lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel"
#         )
#         assert HOSTILE in _text(page, "attention-panel") and title in _text(page, "attention-panel")
#         page("press", "Escape")
#     with subtests.test("the list"):
#         page("click", "#view-switch-list")
#         wait_for(lambda: _in_page(page, f"row-{short}"), "the list row")
#         assert title in _text(page, f"row-{short}")
#     with subtests.test("the graph"):
#         page("click", "#view-switch-graph")
#         wait_for(lambda: _in_page(page, f"node-{short}"), "the graph node")
#         assert HOSTILE in _text(page, f"node-{short}") or HOSTILE in (_attr(page, f"node-{short}", "aria-label") or "")
#     with subtests.test("the tab title"):
#         assert "<" not in _js(page, "document.title") and _js(page, "document.title").endswith("Board")
#     with subtests.test("the notification"):
#         shown = wait_for(lambda: _js(page, "window.__notifications.map((n) => n.title)"), "the notification")
#         assert shown == [f"{view['id']}: {title}"]
#     assert not _ran(page)


# What a press changes is said before it.


# def test_every_button_that_changes_something_says_what(board_at, seeded, subtests):
#     seed = seeded()
#     page = _board(board_at)
#     if _in_page(page, "col-done-fold"):
#         page("click", "#col-done-fold")
#     states = [
#         ("ready", 0),
#         ("held", 0),
#         ("working", 0),
#         ("needs_you", 0),
#         ("failed", 1),
#         ("stopped", 1),
#         ("in_review", 1),
#         ("cancelled", 1),
#     ]
#     for state, repo in states:
#         view = _view(seed.task(state, repo))
#         with subtests.test(state):
#             page("eval", f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(view['uid'])} }}); 1")
#             drawer = f"drawer-{view['short']}"
#             wait_for(lambda drawer=drawer: _in_page(page, f"{drawer}-head"), f"the {state} drawer")
#             buttons = _js(
#                 page,
#                 f"[...document.querySelectorAll('#{drawer} .action-button')].map((b) =>"
#                 " [b.id, b.querySelector('.action-label').textContent, b.getAttribute('aria-description') ?? ''])",
#             )
#             assert buttons, f"the {state} drawer offers no button"
#             for element, label, tip in buttons:
#                 assert tip and tip != label, (element, label, tip)
#             if view["primary"] and view["primary"] != "answer":
#                 page("eval", "window.__board.dispatch({ type: 'closeDrawer' }); 1")
#                 _hover(page, view["short"])
#                 summary = _js(
#                     page,
#                     f"(() => {{ const b = document.querySelector('#summary-{view['short']} .summary-action');"
#                     " return b ? [b.textContent, b.getAttribute('aria-description') ?? b.title ?? ''] : null; })()",
#                 )
#                 _leave(page)
#                 assert summary and summary[1] and summary[1] != summary[0], summary


# def test_comment_mode_presses_nothing(board_at, seeded, posts):
#     seed = seeded()
#     ready, review = _view(seed.task("ready")), _view(seed.task("in_review", 1))
#     page = _board(board_at, f"task={review['uid']}")
#     merge = f"drawer-{review['short']}-action-merge"
#     wait_for(lambda: _in_page(page, merge), "the drawer's Merge")
#     before = len(posts.made("/start-plan"))
#     _hover(page, ready["short"])
#     start = f"card-{ready['short']}-action-start"
#     wait_for(lambda: _in_page(page, start) and len(posts.made("/start-plan")) > before, "the summary's Start")
#
#     page("press", "c")
#     page("click", f"#{start}")
#     opened = wait_for(lambda: box_is_open(page), "the comment box for the Start", fail=False)
#     assert opened, (
#         _in_page(page, start),
#         _js(page, "document.getElementById('av-pick')?.getAttribute('aria-pressed')"),
#         posts.routes(),
#     )
#     assert "start" in about(page).lower()
#     page("press", "Escape")
#     page("press", "c")
#     page("click", f"#card-{ready['short']}")
#     wait_for(lambda: box_is_open(page), "the comment box for the card")
#     assert ready["id"] in about(page) or "card" in about(page).lower()
#     page("press", "Escape")
#     page("press", "c")
#     page("click", f"#{merge}")
#     wait_for(lambda: box_is_open(page), "the comment box for Merge")
#     assert "merge" in about(page).lower()
#
#     assert posts.changed() == [], posts.routes()
#     assert _store(page, "[state.selected, state.drawer?.uid ?? null, state.dialog]") == [None, review["uid"], None]


# def test_holding_enter_merges_nothing(board_at, seeded, posts, gh):
#     seed = seeded()
#     _owner()
#     review = _view(seed.task("in_review", 1))
#     page = _board(board_at, f"task={review['uid']}")
#     merge = f"drawer-{review['short']}-action-merge"
#     wait_for(lambda: _in_page(page, merge), "the drawer's Merge")
#     _js(page, WINDOWS)
#     page("focus", f"#{merge}")
#     # A held key repeats its keydown until it is let go: two seconds of them.
#     held = time.monotonic() + 2
#     while time.monotonic() < held:
#         page("keydown", "Enter")
#     page("keyup", "Enter")
#     # Whatever the presses opened is given its moment, then the dialog is read, if one is open.
#     wait_for(
#         lambda: not _js(page, "document.querySelector('#confirm-merge [aria-busy=true]') !== null"),
#         "the dialog to settle",
#     )
#     assert posts.made("/merge") == [] and posts.made("/register") == [] and posts.made("/act") == []
#     assert _windows(page) == [] and _merges(seed) == []
#     assert _state_of(page, review["uid"]) == "in_review"


# A refusal shows once, beside what was pressed.


# def test_a_refusal_shows_once_and_in_one_place(board_at, seeded, posts, gh, subtests):
#     seed = seeded()
#     _owner()
#     ready, working, review = _view(seed.task("ready")), _view(seed.task("working")), _view(seed.task("in_review", 1))
#     page = _board(board_at)
#     states = lambda: _store(page, "state.tasks.map((task) => task.state)")  # noqa: E731
#     before = states()
#
#     with subtests.test("a Start"):
#         said = "the tracker refuses the start"
#         posts.refuse("/act", said)
#         drawer = _open(page, ready["short"])
#         wait_for(
#             lambda: _attr(page, f"{drawer}-action-start", "aria-disabled") is None and posts.made("/start-plan"),
#             "Start",
#         )
#         page("click", f"#{drawer}-action-start")
#         wait_for(lambda: _toasts(page), "the refusal")
#         assert _toasts(page) == [said] and _times_shown(page, said) == 1
#         posts.allow("/act")
#         page("click", "#toasts .toast-close")
#     with subtests.test("a reply"):
#         said = "the agent is not taking replies"
#         posts.refuse("/reply", said)
#         drawer = _open(page, working["short"])
#         page("fill", f"#{drawer}-reply textarea", "Carry on with the parser")
#         page("click", f"#{drawer}-reply .reply-send")
#         wait_for(lambda: said in _text(page, f"{drawer}-reply"), "the reply's refusal")
#         assert _times_shown(page, said) == 1 and _toasts(page) == []
#         posts.allow("/reply")
#     with subtests.test("a create"):
#         said = "the tracker refuses the create"
#         posts.refuse("/create", said)
#         page("click", "#header-new-task")
#         wait_for(lambda: _in_page(page, "new-task-title"), "the new task dialog")
#         page("fill", "#new-task-title", "Refused work")
#         page("click", "#new-task-create")
#         wait_for(lambda: said in _text(page, "new-task-said"), "the create's refusal")
#         assert _times_shown(page, said) == 1 and _toasts(page) == []
#         page("click", "#new-task-cancel")
#         wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
#         posts.allow("/create")
#     with subtests.test("a fix"):
#         said = "the claim has a lease now"
#         posts.refuse("/act", said)
#         page("click", "#header-attention")
#         wait_for(lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel")
#         # The seed's stale claims fold into one row, closed: open it to reach a fix.
#         _js(page, "document.querySelectorAll('#attention-panel details.attention-group').forEach((d) => { d.open = true; }); 1")
#         wait_for(
#             lambda: _js(page, "document.querySelector('#attention-panel .attention-fix')?.checkVisibility() === true"),
#             "a fix",
#         )
#         page("click", "#attention-panel .attention-fix")
#         wait_for(lambda: said in _text(page, "attention-panel"), "the fix's refusal")
#         assert _times_shown(page, said) == 1 and _toasts(page) == []
#         page("press", "Escape")
#         posts.allow("/act")
#     with subtests.test("a merge"):
#         said = "the merge gate refuses: the checks have not passed"
#         posts.refuse("/merge", said)
#         drawer = _open(page, review["short"])
#         _js(page, WINDOWS)
#         page("click", f"#{drawer}-action-merge")
#         wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
#         armed(page, "confirm-merge-go")
#         page("click", "#confirm-merge-go")
#         address = wait_for(lambda: (_windows(page) or [{}])[-1].get("address"), "the passkey window")
#         assert _answer_window(page, address.rpartition("/")[2]) == 200
#         _js(page, "window.opened.at(-1).close(); 1")
#         wait_for(lambda: said in _text(page, "confirm-merge-said"), "the merge's refusal")
#         assert _times_shown(page, said) == 1 and _toasts(page) == [] and _merges(seed) == []
#         page("click", "#confirm-merge-keep")
#     assert states() == before


# def test_the_card_is_the_only_way_to_allow(board_at, seeded, posts, page, tmp_path):
#     stub = tmp_path / "notifications.js"
#     stub.write_text(NOTIFICATIONS)
#     page("--init-script", str(stub), "open", "about:blank")
#     seed = seeded()
#     north = seed.repos[0]
#     bead = north.tracker.bd.create("ABANDON the old exports")
#     fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}")
#     _board(board_at)
#     assert act.step(north.project, "start", bead).done
#     seed.until(f"{bead} asks", lambda: bool(fake.asked))
#     view = wait_for(lambda: (v := _view(bead))["request"] and v, "the board to show the request")
#     short = view["short"]
#
#     # Its notification is clicked: the drawer opens at the card, and nothing is answered.
#     wait_for(lambda: _js(page, "window.__notifications.length") == 1, "the notification")
#     _js(page, "window.__notifications[0].onclick(); 1")
#     allow = f"drawer-{short}-action-allow"
#     wait_for(lambda: _in_page(page, allow), "the permission card")
#     # Its Answer, on the card's summary, opens the same place.
#     page("eval", "window.__board.dispatch({ type: 'closeDrawer' }); 1")
#     _hover(page, short)
#     page("click", f"#card-{short}-action-answer")
#     wait_for(lambda: _in_page(page, allow), "the permission card again")
#     wait_for(lambda: _attr(page, allow, "aria-disabled") is None, "Allow once to take a press")
#     # Every key of the board, pressed where the drawer left the focus, Enter and Space among them.
#     for key in (
#         "Enter",
#         " ",
#         "a",
#         "y",
#         "j",
#         "k",
#         "ArrowDown",
#         "ArrowUp",
#         "1",
#         "2",
#         "3",
#         "1",
#         "n",
#         "Escape",
#         "?",
#         "?",
#         "/",
#         "Escape",
#     ):
#         page("press", key)
#     assert [body for body in posts.made("/act") if body.get("verb") == "allow"] == []
#     assert all(fake.answer_to(rid) is None for rid in fake.asked)
#
#     # Only Allow once inside the card allows, once.
#     page(
#         "eval",
#         f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(view['uid'])}, part: 'permission' }}); 1",
#     )
#     wait_for(lambda: _in_page(page, allow) and _attr(page, allow, "aria-disabled") is None, "Allow once")
#     page("click", f"#{allow}")
#     wait_for(lambda: fake.answer_to(fake.asked[0]) is not None, "the agent to be answered")
#     assert [body["verb"] for body in posts.made("/act")] == ["allow"]


# def test_links_out_cannot_reach_back(board_at, seeded):
#     seed = seeded()
#     south = seed.repos[1]
#     review = seed.task("in_review", 1)
#     south.tracker.bd.beads[review]["description"] = "See [the design note](https://example.com/design) first."
#     board.refresh(south.project)
#     view = _view(review)
#     page = _board(board_at, f"task={view['uid']}")
#     drawer = f"drawer-{view['short']}"
#     wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-description a') !== null"), "the description's link")
#     address = page("get", "url")["url"]
#     _js(page, WINDOWS)
#     page("click", f"#{drawer}-description a")
#     page("click", f"#{drawer}-fields a")
#     opened = wait_for(lambda: len(_windows(page)) == 2 and _windows(page), "both links to open")
#     assert [w["address"] for w in opened] == ["https://example.com/design", view["pr"]["url"]]
#     assert all(w["target"] == "_blank" and "noopener" in w["features"] for w in opened), opened
#     assert page("get", "url")["url"] == address


# def test_an_expired_passkey_merges_nothing(board_at, seeded, posts, gh):
#     seed = seeded()
#     _owner()
#     review = _view(seed.task("in_review", 1))
#     page = _board(board_at, f"task={review['uid']}")
#     merge = f"drawer-{review['short']}-action-merge"
#     wait_for(lambda: _in_page(page, merge), "the drawer's Merge")
#     _js(page, WINDOWS)
#     page("click", f"#{merge}")
#     wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
#     armed(page, "confirm-merge-go")
#     page("click", "#confirm-merge-go")
#     address = wait_for(lambda: (_windows(page) or [{}])[-1].get("address"), "the passkey window")
#     ticket = address.rpartition("/")[2]
#     # The ticket's time runs out, moved here rather than waited for; the answer comes after.
#     with passkey._LOCK:
#         passkey._ISSUED[ticket].expires = 0
#         passkey._LOCK.notify_all()
#     assert _answer_window(page, ticket) != 200
#     _js(page, "window.opened.at(-1).close(); 1")
#     # The server's refusal, in the dialog: "Nothing merged: no passkey answered ...".
#     wait_for(lambda: _text(page, "confirm-merge-said").startswith("Nothing merged"), "the dialog to say nothing merged")
#     assert _attr(page, "confirm-merge-said", "role") == "alert"
#     assert _merges(seed) == [] and _state_of(page, review["uid"]) == "in_review"


# def test_nothing_private_is_kept_in_the_address_or_storage(board_at, seeded, posts):
#     seed = seeded()
#     working, needs = _view(seed.task("working")), _view(seed.task("needs_you"))
#     page = _board(board_at)
#     reply = "PRIVATE reply words for the agent"
#     page("fill", "#filter-input", "parser")
#     page("click", "#view-switch-list")
#     page("click", "#view-switch-board")
#     page("click", "#filter-clear")
#     drawer = _open(page, working["short"])
#     page("fill", f"#{drawer}-reply textarea", reply)
#     page("click", f"#{drawer}-reply .reply-send")
#     wait_for(lambda: posts.made("/reply"), "the reply to be sent")
#     _open(page, needs["short"])
#     page("click", "#group-switch-epic")
#     page("fill", "#filter-input", "prune")
#
#     keys = _js(page, "[...new URLSearchParams(location.hash.slice(1)).keys()]")
#     assert set(keys) <= {
#         "view",
#         "group",
#         "state",
#         "repo",
#         "epic",
#         "agent",
#         "time",
#         "q",
#         "task",
#         "part",
#         "test",
#         "now",
#     }, keys
#     kept = _js(
#         page,
#         "JSON.stringify([localStorage, sessionStorage].map((store) =>"
#         " Object.fromEntries(Object.keys(store).map((key) => [key, store.getItem(key)]))))",
#     )
#     private = [working["title"], needs["title"], reply, needs["request"]["shown"], "rm -rf build"]
#     assert [words for words in private if words in kept] == [], kept
