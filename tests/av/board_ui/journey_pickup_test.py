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
import time
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act, core, passkey, pulls, views
from avlib.routes import board_events, board_repos, shell
from browser_support import AGENT_BROWSER, make_fixtures, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

GUARD = 0.6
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
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])
    acp.listen(board_events.activity)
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


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _view(bead: str) -> dict:
    return next(view for view in views.snapshot(board_repos.gather())["tasks"] if view["id"] == bead)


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
    page.shot("card-summary")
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
    page.shot("board-loaded")
    return page


def _open(page, uid: str, short: str) -> None:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    wait_for(lambda: _in_page(page, f"drawer-{short}-head"), "the drawer")
    page.shot("drawer-open")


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
    return {"state": "needs_you", "column": "needs_you", "label": "Needs you", "line": line,
            "primary": "reply", "actions": [reply | {"primary": True}, *others]}


def _alert_after(page, uid: str, working: dict) -> None:
    """A later change that does raise an alert, waited for: what was not raised before it never will
    be. The task `uid` turns Needs you with the actions of the Working view `working`."""
    _feed(page, uid, **_needs_you(working, "The agent asks which branch to use."))
    wait_for(lambda: uid in _notified(page), "the later alert")
    page.shot("later-alert")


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
    page.shot("review-posted")
    assert posts.verbs() == ["review"]


def test_a_running_review_shows_in_the_chip(board_at, seeded):
    seed = seeded()
    view = _view(seed.task("in_review", 1))
    short = view["short"]
    page = _board(board_at)
    _feed(page, view["uid"], label="In review, reviewing")
    wait_for(lambda: _summary(page, short)["label"] == "In review, reviewing", "the summary to read the review")
    page.shot("reviewing")
    assert _card(page, short) == ("in_review", "in_review")
    _open(page, view["uid"], short)
    assert _chip(page, short) == "In review, reviewing"
    cause = "the reviewer's process ended before it wrote its findings"
    _feed(page, view["uid"], label=f"In review, review failed: {cause}", line=cause)
    wait_for(lambda: _chip(page, short) == f"In review, review failed: {cause}", "the chip to say the cause")
    page.shot("review-failed")
    assert _card(page, short) == ("in_review", "in_review")


def test_behind_main_shows_on_a_stopped_task(board_at, seeded):
    seed = seeded()
    view = _view(seed.task("stopped", 1))
    short = view["short"]
    page = _board(board_at)
    _open(page, view["uid"], short)
    before = _bar(page, short)
    _feed(page, view["uid"], label="Stopped, behind main")
    wait_for(lambda: _chip(page, short) == "Stopped, behind main", "the chip to say behind main")
    page.shot("behind-main")
    assert _bar(page, short) == before
    page("eval", "window.__board.dispatch({ type: 'closeDrawer' }); 1")
    shown = _summary(page, short)
    assert shown["label"] == "Stopped, behind main" and shown["verb"] == view["primary"]


def test_a_task_taken_back_changes_in_place(board_at, seeded, page, tmp_path):
    _alerting(page, tmp_path)
    seed = seeded()
    view, other = _view(seed.task("working")), _view(seed.task("ready"))
    short = view["short"]
    _board(board_at)
    _feed(page, view["uid"], state="stopped", label="Handed to a terminal", primary="resume")
    wait_for(lambda: _card(page, short) == ("working", "stopped"), "the hand-off on its card")
    _feed(page, view["uid"], state="working", label="Working", primary=view["primary"])
    wait_for(lambda: _card(page, short) == ("working", "working"), "the card to turn Working in place")
    page.shot("working-in-place")
    assert _summary(page, short)["label"] == "Working"
    _alert_after(page, other["uid"], view)
    assert _notified(page) == [other["uid"]]


def test_an_auto_continued_turn_raises_no_alert(board_at, seeded, page, tmp_path):
    _alerting(page, tmp_path)
    seed = seeded()
    view = _view(seed.task("working"))
    _board(board_at)
    began = _count(page)
    _feed(page, view["uid"], **_needs_you(view, "The agent ended its turn."))
    wait_for(lambda: _card(page, view["short"]) == ("needs_you", "needs_you"), "the turn's end on the card")
    _feed(page, view["uid"], state="working", column="working", label="Working", line=view["line"],
          primary=view["primary"], actions=view["actions"])
    wait_for(lambda: _card(page, view["short"]) == ("working", "working"), "the card back in Working")
    page.shot("back-in-working")
    assert _count(page) == began
    later = _view(seed.task("ready"))
    _alert_after(page, later["uid"], view)
    assert _notified(page) == [later["uid"]]


def test_a_silent_turn_reads_as_needs_you(board_at, seeded, page, tmp_path):
    _alerting(page, tmp_path)
    seed = seeded()
    view = _view(seed.task("working"))
    short = view["short"]
    _board(board_at)
    line = "No word from the agent for 20 minutes"
    _feed(page, view["uid"], **_needs_you(view, line))
    wait_for(lambda: _card(page, short) == ("needs_you", "needs_you"), "the card in Needs you")
    shown = _summary(page, short)
    assert (shown["line"], shown["verb"], shown["words"]) == (line, "reply", "Reply")
    wait_for(lambda: _notified(page), "the alert")
    page.shot("needs-you-alert")
    assert _notified(page) == [view["uid"]]


def test_a_failure_kept_over_a_restart_offers_try_again(board_at, seeded):
    seed = seeded()
    failed, working = _view(seed.task("failed", 1)), _view(seed.task("working"))
    short = working["short"]
    page = _board(board_at)
    cause = "the agent's process ended when av restarted"
    _feed(page, working["uid"], state="failed", column="needs_you", label=f"Failed: {cause}", line=cause,
          primary="try_again", actions=failed["actions"])
    wait_for(lambda: _card(page, short) == ("needs_you", "failed"), "the card in Failed")
    page.shot("failed")
    shown = _summary(page, short)
    assert (shown["label"], shown["line"], shown["verb"], shown["words"]) == (f"Failed: {cause}", cause, "try_again", "Try again")


def test_a_drive_held_task_offers_nothing(board_at, seeded):
    seed = seeded()
    view = _view(seed.task("working"))
    short = view["short"]
    page = _board(board_at)
    label = "Working: /todo drive (claude abcd1234)"
    _feed(page, view["uid"], label=label, primary="", actions=[])
    wait_for(lambda: _js(page, f"document.getElementById('card-{short}')?.getAttribute('aria-label') ?? ''").endswith(label), "the label")
    page.shot("drive-held")
    assert _card(page, short) == ("working", "working")
    shown = _summary(page, short)
    assert (shown["label"], shown["verb"]) == (label, "")
    _open(page, view["uid"], short)
    assert _bar(page, short) == []
    box = _js(page, f"(() => {{ const el = document.getElementById('drawer-{short}-actions');"
                    " return [el.children.length, el.getBoundingClientRect().height]; })()")
    assert box == [0, 0], box


def test_a_plan_epic_can_be_started(board_at, seeded, subtests):
    seed = seeded()
    north = seed.repos[0]
    epic = next(b for b, held in north.tracker.bd.beads.items() if held["issue_type"] == "epic")
    view, ready = _view(epic), _view(seed.task("ready"))
    short = view["short"]
    start = next(each for each in ready["actions"] if each["verb"] == "start")
    page = _board(board_at)

    def offered() -> None:
        _feed(page, view["uid"], primary="start", actions=[start])

    def bar_starts() -> bool:
        return wait_for(lambda: _in_page(page, f"drawer-{short}-action-start"), "the epic's Start in its drawer")

    with subtests.test("the board with no grouping"):
        offered()
        wait_for(lambda: _in_page(page, f"card-{short}"), "the epic's card")
        page.shot("epic-card")
        assert _summary(page, short)["verb"] == "start"
    with subtests.test("the list"):
        page("click", "#view-switch-list")
        wait_for(lambda: _in_page(page, f"row-{short}"), "the epic's row")
        page.shot("epic-row")
        page("click", f"#row-{short}")
        bar_starts()
        page("eval", "window.__board.dispatch({ type: 'closeDrawer' }); 1")
    with subtests.test("the graph"):
        page("click", "#view-switch-graph")
        wait_for(lambda: _in_page(page, f"node-{short}"), "the epic's node")
        page.shot("epic-node")
        page("click", f"#node-{short}")
        bar_starts()
        page("eval", "window.__board.dispatch({ type: 'closeDrawer' }); 1")
    with subtests.test("by epic, through the lane head"):
        page("click", "#view-switch-board")
        page("click", "#group-switch-epic")
        head = wait_for(lambda: _js(page, "[...document.querySelectorAll('.lane-open')].find((b) =>"
                                          f" b.textContent === {json.dumps(view['title'])})?.id ?? ''"), "the epic's lane head")
        offered()
        page("click", f"#{head}")
        bar_starts()


def test_the_merge_answer_is_shown_whole(board_at, seeded, monkeypatch):
    seed = seeded()
    south = seed.repos[1]
    view = _view(seed.task("in_review", 1))
    # Two tasks run beside the one merged, and the seed's Stopped task waits: the merge tells the two
    # to update and marks the third Behind main, and its answer says so after what it merged.
    for title in ("WAIT on the docs build", "WAIT on the lint run"):
        bead = south.tracker.bd.create(title)
        assert act.step(south.project, "start", bead).done
        seed.until(f"{bead} works", lambda bead=bead: acp.held(south.project).get(bead, {}).get("status") == "working")

    def gh_view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", gh_view)
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    merged = shell._POSTS["/merge"]
    answers: list[dict] = []

    def kept(row, body):
        answers.append(merged(row, body))
        return answers[-1]

    monkeypatch.setitem(shell._POSTS, "/merge", kept)
    page = _board(board_at, f"task={view['uid']}")
    wait_for(lambda: _in_page(page, f"drawer-{view['short']}-action-merge"), "Merge")
    _js(page, WINDOWS)
    page("click", f"#drawer-{view['short']}-action-merge")
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
    time.sleep(GUARD + 0.2)
    page("click", "#confirm-merge-go")
    _use_passkey(page)
    [answer] = wait_for(lambda: answers, "the merge's answer")
    assert answer["done"], answer
    assert "Told 2 running tasks to update their branch" in answer["said"] and "Behind main" in answer["said"]
    wait_for(lambda: _text(page, "confirm-merge-said") == answer["said"], "the dialog to say the whole answer")
    page.shot("merge-answer")


def _use_passkey(page) -> None:
    """Answer the passkey window's challenge with the owner's assertion, as the window posts it."""
    address = wait_for(lambda: (_js(page, "window.opened.map((w) => w.address)") or [""])[-1], "the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {"Host": host, "Content-Type": "application/json", "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")
