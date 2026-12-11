"""The Needs you count and the desktop alerts in a real Chrome driven by agent-browser: the header
tool's count and the press that layers its filter on the filters already chosen (Restore puts
them back), the count in the tab's title, the Alerts
switch and the one notification a new permission request or a new Needs you entry raises — each
check of the ticket's acceptance table on the seeded board. A starting state is reached through the
address or an id of the frame, never through a control another ticket draws. `window.Notification`
is replaced by a recorder before the page's scripts run, so no test waits on Chrome's own prompt.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import urllib.parse
import urllib.request

import pytest
from avlib import core
from avlib.acp import supervisor
from avlib.act import hooks
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks: the listeners this file runs under
    never call `serve`, so an agent's change would settle its refresh with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


def _needs_you() -> list[dict]:
    """The views of the tasks the Needs you column holds, as the server sees them now."""
    return [view for view in _tasks() if view["column"] == "needs_you"]


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


def _store_view(page, uid: str) -> dict | None:
    """The task's view as the page's store holds it, or None."""
    return _state(page, f"state.tasks.find((t) => t.uid === {json.dumps(uid)}) ?? null")


def _notified(page, uid: str | None = None) -> list[dict]:
    """The notifications the page's recorder holds, all of them or the ones tagged `uid`."""
    all_of = "(window.__notifications ?? []).map((n) => ({title: n.title, body: n.body, tag: n.tag, closed: n.closed}))"
    if uid is None:
        return _js(page, all_of)
    return _js(page, f"{all_of}.filter((n) => n.tag === {json.dumps(uid)})")


def _shown(page, tasks: list[dict]) -> list[str]:
    """The `card-<short>` ids the page draws for `tasks`, sorted."""
    known = {f"card-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        "[...document.querySelectorAll('[id^=\"card-\"]')].filter((el) => el.checkVisibility()).map((el) => el.id)",
    )
    return sorted(found for found in drawn if found in known)


def _badge(page) -> str:
    """What the Needs you tool's count reads, "" while it shows none."""
    return _js(page, "document.querySelector('#header-needs-you .tool-count')?.textContent ?? ''")


def _tool_says(page, element_id: str) -> str:
    """The text the tool's button reads."""
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


# The script that stands in for the browser's Notification API, registered as a page init script so
# it is in place before the board's own scripts run: a recorder with a `permission` the test sets
# and a `requestPermission` that grants, as Chrome does when the owner allows its prompt.
_STUB = """
(() => {
  const shown = [];
  class FakeNotification extends EventTarget {
    constructor(title, options = {}) {
      super();
      this.title = String(title);
      this.body = String(options.body ?? "");
      this.tag = String(options.tag ?? "");
      this.onclick = null;
      this.closed = false;
      shown.push(this);
    }
    static requestPermission() {
      FakeNotification.requested += 1;
      if (FakeNotification.permission === "default") FakeNotification.permission = ANSWER;
      return Promise.resolve(FakeNotification.permission);
    }
    close() { this.closed = true; }
    click() { this.onclick?.({ type: "click" }); }
  }
  FakeNotification.permission = PERMISSION;
  FakeNotification.requested = 0;
  window.__notifications = shown;
  window.Notification = FakeNotification;
})();
"""


def _notifications(page, tmp_path, permission: str = "granted", answer: str = "granted") -> None:
    """Register the recorder as this page's `Notification`, in place before the board's scripts run:
    the init script an open registers is replayed into every later navigation of the session.
    `answer` is what its `requestPermission` leaves and resolves when the prompt is asked."""
    stub = tmp_path / f"notifications-{permission}-{answer}.js"
    stub.write_text(_STUB.replace("PERMISSION", json.dumps(permission)).replace("ANSWER", json.dumps(answer)))
    page("--init-script", str(stub), "open", "about:blank")


def _act(page, body: dict) -> dict:
    """What the board's /act route answers `body`, posted with the headers its own shell sends."""
    base = urllib.parse.urlsplit(page("get", "url")["url"])
    # The page's host is `<id>.localhost`, a name only a browser resolves: the test reaches the same
    # server on loopback and names the page in Host, as the browser's own request does.
    request = urllib.request.Request(
        f"http://{core.HOST}:{base.port}{base.path.rstrip('/')}/act",
        data=json.dumps(body).encode(),
        headers={
            "Host": base.netloc,
            "Content-Type": "application/json",
            "Origin": f"{base.scheme}://{base.netloc}",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.loads(answer.read())


def _ask(seed, state: str, repo: int = 0) -> dict:
    """Prompt the seeded task's agent with the fake's ask word, and answer the task's view once its
    permission request is on the board."""
    bead = seed.task(state, repo)
    project = seed.repos[repo].project
    assert supervisor.send(f"sess-{bead}", "ASK to clear the build folder") is None
    seed.until(f"{bead} waits on a permission", lambda: supervisor.held(project).get(bead, {}).get("status") == "waiting")
    return wait_for(
        lambda: next((view for view in _tasks() if view["id"] == bead and view["request"]), None),
        "the request to reach the board",
    )


def test_the_count_follows_needs_you(board_at, page):
    page, seed = board_at()
    needs = _needs_you()
    assert len(needs) > 1  # the seeded board holds several: the ask, the failed and the stopped
    wait_for(lambda: _js(page, "document.title") == f"({len(needs)}) Board", "the count in the tab title")
    assert _badge(page) == str(len(needs))

    # One of them is dealt with through the server's act route, as the card's own button posts it.
    stopped = _view(seed, "stopped", 1)
    answer = _act(page, {"verb": "cancel", "repo": stopped["repo"], "bead": stopped["id"]})
    assert answer["done"], answer
    wait_for(lambda: _js(page, "document.title") == f"({len(needs) - 1}) Board", "the count to drop")
    assert _badge(page) == str(len(needs) - 1)


def test_a_new_request_notifies_once(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    working = _view(seed, "working")
    bead = working["id"]
    # The ask is queued while the task's turn runs; ending the turn moves the task into Needs you,
    # and then the request opens: two ways to alert, and still one notification.
    assert supervisor.send(f"sess-{bead}", "ASK to clear the build folder") is None
    seed.agents[bead].release()
    seed.until(
        f"{bead} waits on a permission",
        lambda: supervisor.held(seed.repos[0].project).get(bead, {}).get("status") == "waiting",
    )
    wait_for(lambda: _notified(page, working["uid"]), "the notification for the request")
    [note] = _notified(page)
    assert note["tag"] == working["uid"]



def test_a_notification_click_opens_the_card(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    asking = _ask(seed, "in_review", 1)
    wait_for(lambda: _notified(page, asking["uid"]), "the notification")
    _js(page, "window.__notifications[0].click()")
    wait_for(lambda: _state(page, "state.drawer?.uid") == asking["uid"], "the drawer to open")
    assert _state(page, "state.drawer") == {"uid": asking["uid"], "part": "permission"}
    wait_for(lambda: _in_page(page, f"drawer-{asking['short']}-permission"), "the permission part")



def test_a_reload_does_not_notify_again(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    asking = _view(seed, "needs_you")
    assert asking["request"]  # its permission request was already open when the page loaded
    # A second task's alert proves the wait the first one's window would have taken has passed.
    working = _view(seed, "working")
    seed.agents[working["id"]].release()
    wait_for(lambda: _notified(page, working["uid"]), "the other task's notification")
    assert _notified(page, asking["uid"]) == []



def test_alerts_off_stays_off(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the switch to read on")
    page("click", "#header-notify")
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the switch to read off")

    asking = _ask(seed, "in_review", 1)
    wait_for(lambda: (_store_view(page, asking["uid"]) or {}).get("request"), "the request to reach the page")
    wait_for(lambda: _state(page, "state.notices.length") == 0, "the notice to be dismissed silently")

    # With the switch back on, a second task's alert proves no notification hid behind the off one.
    page("click", "#header-notify")
    working = _view(seed, "working")
    seed.agents[working["id"]].release()
    wait_for(lambda: _notified(page, working["uid"]), "the second task's notification")
    assert _notified(page, asking["uid"]) == []

    page("click", "#header-notify")
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the switch back off")
    page("reload")
    wait_for(lambda: _in_page(page, "app-header"), "the board to load again")
    assert "Alerts off" in _tool_says(page, "header-notify")
    assert _notified(page) == []



def test_alerts_denied_offers_reenable(board_at_readonly, page, tmp_path):
    _notifications(page, tmp_path, permission="denied")
    page, _seed = board_at_readonly()
    wait_for(lambda: _in_page(page, "header-notify"), "the tool")
    # Denied is no dead end: the tool stays pressable, and its label says what blocks it.
    assert _js(page, "document.getElementById('header-notify').getAttribute('aria-disabled')") is None
    assert "Alerts blocked" in _tool_says(page, "header-notify")
    tip = _js(page, "document.getElementById('header-notify').ariaDescription") or ""
    assert "allow" in tip.lower() and "notification" in tip.lower() and "Chrome" in tip
    # Its press opens the way back, with the denied reason and where to allow the site again.
    page("click", "#header-notify")
    wait_for(lambda: _in_page(page, "notify-denied"), "the denied explanation")
    text = _js(page, "document.getElementById('notify-denied').textContent")
    assert "allow" in text.lower() and "notification" in text.lower() and "Chrome" in text
    # Allowed again in the browser's settings, the switch comes back when the page regains focus.
    _js(page, "window.Notification.permission = 'granted'; window.dispatchEvent(new Event('focus'))")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the switch back on")



def test_the_needs_you_tool_filters_to_them(board_at_readonly, page):
    page, seed = board_at_readonly()
    needs = _needs_you()
    wait_for(lambda: _in_page(page, "header-needs-you"), "the tool")
    page("click", "#header-needs-you")
    wait_for(lambda: "state=needs_you" in _fragment(page), "the state filter to reach the address")
    wait_for(
        lambda: _shown(page, needs) == sorted(f"card-{view['short']}" for view in needs),
        "the Needs you cards to show",
    )
    others = [view for view in _tasks() if view["column"] != "needs_you"]
    assert _shown(page, others) == []



def test_zero_needs_you_shows_no_count(board_at, page):
    page, _seed = board_at(repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "header-needs-you"), "the tool")
    assert _js(page, "document.querySelector('#header-needs-you .tool-count') === null")
    assert _js(page, "document.title") == "Board"



def test_the_count_ignores_the_filter(board_at_readonly, page):
    page, seed = board_at_readonly("state=working")
    needs = _needs_you()
    wait_for(lambda: _in_page(page, "app-header"), "the board")
    wait_for(lambda: _shown(page, needs) == [], "the filter to hide every Needs you card")
    wait_for(lambda: _js(page, "document.title") == f"({len(needs)}) Board", "the count in the tab title")
    assert _badge(page) == str(len(needs))



def test_the_first_press_asks_and_turns_alerts_on(board_at_readonly, page, tmp_path):
    _notifications(page, tmp_path, permission="default")
    page, seed = board_at_readonly()
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the tool to read off")
    page("click", "#header-notify")
    wait_for(lambda: _js(page, "window.Notification.requested") == 1, "the permission request")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the tool to read on")



def test_a_task_that_starts_waiting_notifies_once(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    working = _view(seed, "working")
    seed.agents[working["id"]].release()  # its turn ends: the agent waits for a reply now
    view = wait_for(
        lambda: next(
            (v for v in _tasks() if v["uid"] == working["uid"] and v["column"] == "needs_you"), None
        ),
        "the task to reach Needs you",
    )
    [note] = wait_for(lambda: _notified(page, working["uid"]), "the notification")
    assert note["tag"] == working["uid"]
    assert working["id"] in note["title"] and working["title"] in note["title"]
    assert view["label"] in note["body"]



def test_a_passing_needs_you_raises_no_alert(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    working = _view(seed, "working")
    seed.agents[working["id"]].release()  # its turn ends: the task enters Needs you
    wait_for(
        lambda: (_store_view(page, working["uid"]) or {}).get("column") == "needs_you",
        "the task to reach Needs you",
    )
    # and it is set working again well inside the alert's wait.
    assert supervisor.send(f"sess-{working['id']}", "WAIT for the rest of the suite") is None
    wait_for(
        lambda: (_store_view(page, working["uid"]) or {}).get("column") == "working",
        "the task to leave Needs you",
    )
    # A second task's alert proves the first one's window passed with nothing shown.
    asking = _ask(seed, "in_review", 1)
    wait_for(lambda: _notified(page, asking["uid"]), "the other task's notification")
    assert _notified(page, working["uid"]) == []



def test_a_notice_names_the_task_and_the_ask(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    asking = _ask(seed, "in_review", 1)
    [note] = wait_for(lambda: _notified(page, asking["uid"]), "the notification")
    assert asking["id"] in note["title"] and asking["title"] in note["title"]
    asks = asking["request"]["wants"].replace("wants to", "asks to")
    assert asks in note["body"]



@pytest.mark.parametrize("first_shown", [False, True])
def test_a_replacement_request_replaces_the_previous_alert(board_at, first_shown):
    page, seed = board_at()
    _js(page, _STUB.replace("PERMISSION", '"granted"').replace("ANSWER", '"granted"'))
    asking = _ask(seed, "in_review", 1)
    uid = asking["uid"]
    wait_for(
        lambda: (_store_view(page, uid) or {}).get("request") == asking["request"],
        "the first request to reach the page",
    )
    wait_for(lambda: _state(page, "state.notices.length") == 0, "the first alert to be armed")
    if first_shown:
        wait_for(lambda: _notified(page, uid), "the first alert")
    replacement = {**asking["request"], "id": "replacement", "wants": "wants to do step 102"}
    event = {"type": "permission", "payload": {"task": {**asking, "request": replacement}}}
    _js(page, f"window.__board.dispatch({json.dumps(event)})")
    notes = wait_for(
        lambda: [note for note in _notified(page, uid) if not note["closed"] and "step 102" in note["body"]],
        "the replacement alert",
        seconds=5,
    )
    assert len(notes) == 1
    assert [note for note in _notified(page, uid) if not note["closed"]] == notes



def test_an_answered_request_closes_its_notice(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    asking = _ask(seed, "in_review", 1)
    wait_for(lambda: _notified(page, asking["uid"]), "the notification")
    answer = _act(
        page,
        {
            "verb": "allow",
            "repo": asking["repo"],
            "bead": asking["id"],
            "request": str(asking["request"]["id"]),
        },
    )
    assert answer["done"], answer
    wait_for(lambda: _js(page, "window.__notifications[0].closed"), "the notification to close")



def test_the_needs_you_tool_layers_on_the_other_filters(board_at_readonly, page, read_only_seeded):
    built = read_only_seeded()  # build first, so the repo's key and the epic's title are known for the address
    from board_seed import EPIC

    page, seed = board_at_readonly(
        f"repo={built.repos[1].key}&epic={urllib.parse.quote(EPIC.lower())}&q=no-such-task"
    )
    hidden = _view(seed, "needs_you")  # in the repo the filter hides, under no epic, its title unmatched
    wait_for(lambda: _in_page(page, "app-header"), "the board")
    wait_for(lambda: _shown(page, [hidden]) == [], "the filters to hide the task")
    page("click", "#header-needs-you")
    wait_for(lambda: "state=needs_you" in _fragment(page), "the state filter to reach the address")
    # Layered, not cleared: the chosen filters and text stay, Restore is offered, and the
    # task they hide is still hidden under the layered state filter.
    fragment = _fragment(page)
    assert any(part.startswith("repo=") for part in fragment), fragment
    assert any(part.startswith("epic=") for part in fragment), fragment
    assert any(part.startswith("q=") for part in fragment), fragment
    wait_for(lambda: _in_page(page, "filter-restore"), "Restore to be offered")
    assert _shown(page, [hidden]) == []
    page("click", "#filter-restore")
    wait_for(lambda: "state=" not in "&".join(_fragment(page)), "Restore to put the filters back")
    fragment = _fragment(page)
    assert any(part.startswith("repo=") for part in fragment), fragment
    assert any(part.startswith("epic=") for part in fragment), fragment
    assert any(part.startswith("q=") for part in fragment), fragment
    assert not _in_page(page, "filter-restore")
    assert _shown(page, [hidden]) == []



def test_a_grant_redraws_the_tool(board_at, page, tmp_path):
    _notifications(page, tmp_path, permission="default")
    page, _seed = board_at(repos=1, tasks=0)
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the tool to read off")
    page("click", "#header-notify")
    wait_for(lambda: _js(page, "window.Notification.requested") == 1, "the permission request")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the tool to read on", seconds=2)



def test_a_refusal_offers_the_way_back(board_at, page, tmp_path):
    _notifications(page, tmp_path, permission="default", answer="denied")
    page, _seed = board_at(repos=1, tasks=0)
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the tool to read off")
    page("click", "#header-notify")
    wait_for(lambda: _js(page, "window.Notification.requested") == 1, "the permission request")
    wait_for(lambda: "Alerts blocked" in _tool_says(page, "header-notify"), "the tool to read blocked", seconds=2)
    # A refused prompt leaves the path open: the press tells why, and reads the answer again later.
    assert _js(page, "document.getElementById('header-notify').getAttribute('aria-disabled')") is None
    page("click", "#header-notify")
    wait_for(lambda: _in_page(page, "notify-denied"), "the denied explanation")



def test_a_browser_without_notifications_says_so(board_at, page, tmp_path):
    # Where the browser has no Notification API the tip says that, not that a site setting blocks it.
    stub = tmp_path / "no-notifications.js"
    stub.write_text("delete window.Notification;\n")
    page("--init-script", str(stub), "open", "about:blank")
    page, _seed = board_at(repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "header-notify"), "the tool")
    assert _js(page, "document.getElementById('header-notify').getAttribute('aria-disabled')") == "true"
    tip = (_js(page, "document.getElementById('header-notify').ariaDescription") or "").lower()
    assert "browser" in tip and "notification" in tip
    assert "cannot" in tip or "can't" in tip
    assert "site" not in tip



def _accessible_name(page, element_id: str) -> str:
    """What a control's name reads as: its `aria-label`, else its text."""
    return _js(
        page,
        f"((el) => (el.getAttribute('aria-label') || el.textContent).trim())"
        f"(document.getElementById({json.dumps(element_id)}))",
    )


def test_on_and_off_differ_at_a_phone_width(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, _seed = board_at(repos=1, tasks=0)
    page("set", "viewport", "375", "800")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the tool to read on")
    drawn_on = _js(page, "document.querySelector('#header-notify .tool-icon').innerHTML")
    page("click", "#header-notify")
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the tool to read off")
    drawn_off = _js(page, "document.querySelector('#header-notify .tool-icon').innerHTML")
    assert drawn_on != drawn_off  # the mark differs, not the colour alone
    assert "off" in _accessible_name(page, "header-notify")
    page("click", "#header-notify")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the tool back on")
    assert "on" in _accessible_name(page, "header-notify")



def test_the_off_switch_reaches_the_other_tab(board_at, page, tmp_path):
    _notifications(page, tmp_path)
    page, seed = board_at()
    url = _js(page, "location.href")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the switch to read on")
    page("tab", "new", url)  # a second tab on the same board, on the same origin
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the second tab's switch to read on")
    page("tab", "t1")
    page("click", "#header-notify")
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the switch to read off")
    page("tab", "t2")
    wait_for(lambda: "Alerts off" in _tool_says(page, "header-notify"), "the second tab to read off")

    # A request while the second tab is off alerts nowhere in it; back on, a second task's does.
    asking = _ask(seed, "in_review", 1)
    wait_for(lambda: (_store_view(page, asking["uid"]) or {}).get("request"), "the request to reach the tab")
    wait_for(lambda: _state(page, "state.notices.length") == 0, "the notice dismissed silently")
    page("click", "#header-notify")
    wait_for(lambda: "Alerts on" in _tool_says(page, "header-notify"), "the second tab back on")
    working = _view(seed, "working")
    seed.agents[working["id"]].release()
    wait_for(lambda: _notified(page, working["uid"]), "the second task's notification")
    assert _notified(page, asking["uid"]) == []

