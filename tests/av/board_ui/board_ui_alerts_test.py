"""The Needs you count and the desktop alerts in a real Chrome driven by agent-browser: the header
tool's count and the press that shows every task it counts, the count in the tab's title, the Alerts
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
from avlib import acp, act, core
from avlib.routes import board_stream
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
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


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
    assert acp.send(f"sess-{bead}", "ASK to clear the build folder") is None
    seed.until(f"{bead} waits on a permission", lambda: acp.held(project).get(bead, {}).get("status") == "waiting")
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
def _accessible_name(page, element_id: str) -> str:
    """What a control's name reads as: its `aria-label`, else its text."""
    return _js(
        page,
        f"((el) => (el.getAttribute('aria-label') || el.textContent).trim())"
        f"(document.getElementById({json.dumps(element_id)}))",
    )
