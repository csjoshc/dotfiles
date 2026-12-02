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
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    js as _js,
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


def _badge(page) -> str:
    """What the Needs you tool's count reads, "" while it shows none."""
    return _js(page, "document.querySelector('#header-needs-you .tool-count')?.textContent ?? ''")


def _act(page, body: dict) -> dict:
    """What the board's /act route answers `body`, posted with the headers its own shell sends."""
    base = page("get", "url")["url"].split("#", 1)[0].rstrip("/")
    request = urllib.request.Request(
        f"{base}/act",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Origin": "/".join(base.split("/", 3)[:3]),  # the scheme and netloc: what urllib sends as Host
            "Sec-Fetch-Site": "same-origin",
        },
    )
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.loads(answer.read())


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
