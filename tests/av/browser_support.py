"""The plain helpers, constants and stub scripts the browser test files share (a fixture is shared through
conftest.py, never through an import)."""

import base64
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import fixture_upstream
from avlib import core

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures as make_fixtures  # re-exported: conftest's passkey fixtures read it here

AGENT_BROWSER = shutil.which("agent-browser")


def chrome() -> Path | None:
    """The Chrome agent-browser is to drive: `AV_WEB_CHROME` when the caller names one, else the newest
    Playwright build under the real HOME. A test's HOME is a fresh directory, where agent-browser finds
    none, and an installed Playwright browser is what the runtime's own tests already read there."""
    if given := os.environ.get("AV_WEB_CHROME"):
        return Path(given)
    import pwd
    import re

    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    builds = [
        *home.glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"),
        *home.glob(".cache/ms-playwright/chromium-*/chrome-linux-arm64/chrome"),
        *home.glob(".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
        *home.glob("Library/Caches/ms-playwright/chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
    ]

    def revision(path: Path) -> int:
        found = re.search(r"chromium-(\d+)", str(path))
        return int(found[1]) if found else 0

    return max(builds, key=revision, default=None)


# Every poll of a live page is an agent-browser process, so a loaded host (eight workers and the
# container suites of a --strict run) reaches a page's own event later than an idle one does.
def wait_for(read: Callable, what: str, seconds: float = 30, fail: bool = True) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = read()
        if found:
            return found
        time.sleep(0.05)
    if fail:
        raise AssertionError(f"timed out waiting for {what}")
    return None


def delayed(seconds: float, answer: Callable[..., Any] = lambda *_args, **_named: False) -> Callable[..., Any]:
    """`answer`, a fake's, after `seconds`: a harness whose session opens slowly, as a real one's can,
    or any call a test holds long enough for a second press to arrive."""
    def slow(*args, **kwargs):
        time.sleep(seconds)
        return answer(*args, **kwargs)
    return slow


class Gate:
    """A call a test holds open: `hold(call)` answers only once `open` is called, and `entered` is set
    when the held call arrives. For a server-side step that takes longer than a page waits, as a merge
    over a slow network does."""

    def __init__(self) -> None:
        self._open = threading.Event()
        self.entered = threading.Event()

    def open(self) -> None:
        self._open.set()

    def hold(self, call: Callable[..., Any]) -> Callable[..., Any]:
        def held(*args, **kwargs):
            self.entered.set()
            assert self._open.wait(60), "the test never opened the gate"
            return call(*args, **kwargs)
        return held


def until(page: Callable, ready: str, what: str, seconds: float = 10, fail: bool = True) -> Any:
    """Wait for the JS expression `ready` to turn true inside the page. One agent-browser process for
    the whole wait, where polling from here pays one per look (about 90ms each)."""
    script = (
        "new Promise((done) => {"
        f" const deadline = Date.now() + {int(seconds * 1000)};"
        " const look = () => {"
        f" let found = null; try {{ found = ({ready}); }} catch (error) {{ found = null; }}"
        " if (found) return done({ found });"
        " if (Date.now() > deadline) return done({ found: null });"
        " setTimeout(look, 25); };"
        " look(); })"
    )
    found = page("eval", script)["result"]["found"]
    if found is None:
        if fail:
            raise AssertionError(f"timed out waiting for {what}")
        return None
    return found


def visible(page: Callable, selector: str, what: str, seconds: float = 30) -> None:
    """Wait until the page draws the element `selector` names; `what` names it for a failure."""
    until(
        page,
        f"((e) => e !== null && e.checkVisibility())(document.querySelector({json.dumps(selector)}))",
        what,
        seconds,
    )


def api_post(route: str, **named) -> dict:
    """What the test's server answers a POST to one route of its API, sent as the CLI sends it."""
    request = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}{route}",
        data=json.dumps(named).encode(),
        headers={"Authorization": f"Bearer {core.token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        return json.loads(answer.read())


def api_show(**named) -> str:
    """The URL of the page the test's server opens for what `named` names, a file by `path` or an app by `url`
    and `project`, with the session it is bound to. Never `av doc` or `av page`: they run macOS `open`, which
    would raise the user's own browser."""
    return api_post("/api/show", **named)["url"]


def box_is_open(page: Callable) -> bool:
    return page("is", "visible", "#av-comment")["visible"]


def about(page: Callable) -> str:
    """What the open comment box says the comment is about, as the user reads it there."""
    assert page("is", "visible", "#av-comment .av-about")["visible"]
    return page("get", "text", "#av-comment .av-about")["text"]


def add_comment(page: Callable, text: str) -> None:
    """Draft a comment on what is selected."""
    # A selection in a framed page reaches the shell as a message, a moment after the mouse is released.
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page("fill", "#av-comment textarea", text)
    page("click", "#av-comment .av-add")


def comment_on(page: Callable, selector: str, text: str) -> None:
    """Select the word under an inline element of a doc, as a double-click does, and draft a comment on it."""
    page("dblclick", selector)
    add_comment(page, text)


# A test's HTML page has the layout the test gives it, so a point on it is known without asking the page: no
# margin on the body, and every block placed on a row one line high. Never a selector or a script of the test:
# the page is in a frame on another origin, where neither reaches it.
PAGE_AT = (
    0,
    44,
)  # the page's top-left corner in the window: the frame is under the shell's 2.75rem header and has no border
ROW, WIDTH = 40, 600  # the height and the width of a row in pixels; a row ends left of the panel


def placed(row: int) -> str:
    """The style attribute that puts a block on one row of a test page; row 0 is at the top."""
    return (
        f'style="position:absolute;left:0;top:{row * ROW}px;width:{WIDTH}px;height:{ROW}px;margin:0;'
        f'font:20px/{ROW}px sans-serif;white-space:nowrap"'
    )


def line(row: int, html: str) -> str:
    """A paragraph on one row of a test page."""
    return f"<p {placed(row)}>{html}</p>"


def html_page(*blocks: str) -> str:
    return f'<html><body style="margin:0">{"".join(blocks)}</body></html>'


def at(row: int, x: int) -> tuple[int, int]:
    """The point of the window `x` pixels along a row of a test page, half way down the row."""
    return PAGE_AT[0] + x, PAGE_AT[1] + row * ROW + ROW // 2


def select_row(page: Callable, row: int) -> None:
    """Select all the text on one row of a test page: a drag from inside its first letter to past its last."""
    drag(page, at(row, 1), at(row, WIDTH - 1))


def drafts(page: Callable) -> list:
    return page("eval", '[...document.querySelectorAll("#av-drafts li")].map((li) => li.innerText)')["result"]


BELOW = 14  # a row no test page puts anything on


def select_row_again(page: Callable, row: int) -> None:
    """Select a row of a test page that may be selected already. A click on nothing drops that selection first:
    a drag that starts on selected text moves the text, and selects nothing."""
    click_at(page, at(BELOW, 1))
    select_row(page, row)


def passage_on(page: Callable, row: int) -> str | None:
    """The passage a framed page reports when one of its rows is selected, or None when it reports nothing: its
    bridge is not there, or not yet. A test cannot read inside the frame, so it reads what the shell lists for
    a draft on the selection, and removes the draft again. The comment box is closed before and after, and
    the Comment toggle is left as it was: a selection is reported only while it is on."""
    was_on = picking(page)
    comment_mode(page)
    try:
        select_row_again(page, row)
        if not wait_for(lambda: box_is_open(page), "the comment box to open", seconds=2, fail=False):
            return None
        add_comment(page, "read back")
        last = "#av-drafts li:last-child"
        quoted = page("eval", f'document.querySelector("{last} .av-quote").textContent')["result"]
        page("click", f"{last} .av-drop")
        return quoted[1:-1]  # the list shows the passage in quotation marks
    finally:
        comment_mode(page, was_on)


def click_at(page: Callable, point: tuple[float, float]) -> None:
    """Click at one (x, y) of the viewport: the way to a link or a button of a framed page.

    Rounded first: a box's edge is a fraction under any text metrics but macOS's, and agent-browser
    refuses a fractional coordinate as a missing argument rather than clicking nearby."""
    page("mouse", "move", *(str(round(value)) for value in point))
    page("mouse", "down")
    page("mouse", "up")


def stays_closed(page: Callable) -> bool:
    """Whether the comment box is still closed a second on: long enough for a message of the frame to arrive."""
    return wait_for(lambda: box_is_open(page), "the comment box to open", seconds=1, fail=False) is None


def picking(page: Callable) -> bool:
    """Whether the panel's Comment toggle shows on: while it does, a click on the page points at an element."""
    return page("get", "attr", "#av-pick", "aria-pressed")["value"] == "true"


def comment_mode(page: Callable, on: bool = True) -> None:
    """Turn the Comment toggle on, or off: what the user does with `c` before pointing at what a comment is about."""
    if picking(page) != on:
        page("click", "#av-pick")


def drag(page: Callable, start: tuple[float, float], end: tuple[float, float]) -> None:
    """Press the mouse at one (x, y) of the viewport and release it at another, rounded as `click_at`'s
    are: agent-browser takes whole pixels and refuses a fractional coordinate."""
    page("mouse", "move", *(str(round(value)) for value in start))
    page("mouse", "down")
    page("mouse", "move", *(str(round(value)) for value in end))
    page("mouse", "up")


def shows(row: int, script: str) -> tuple[str, str]:
    """The two blocks of a test page that shows on one row what its script found: an empty row, and the script,
    which writes to `state.textContent`."""
    return (
        f'<p {placed(row)} id="state"></p>',
        f'<script>const state = document.getElementById("state")\n{script}</script>',
    )


# What a page's script can try so as to post to its shell's server as the user. %s: the ports and names it
# would work out, and with `routes` and `posted` the addresses and the body to try in place of a filed request.
POSTS = """
const { shellPort, apiPort, contentPort, other, path, routes = ["request"], posted } = %s
const request = JSON.stringify(posted ?? { kind: "chat", text: "filed by the page's script", path })
const pageId = location.hostname.split(".")[0]
const shell = `http://${location.hostname}:${shellPort}`
// The shell's own address, if anything gives it away: where this page was loaded from, or the top window.
const givenAway = [document.referrer]
try { givenAway.push(top.location.href) } catch { /* the top window is on another origin */ }
const targets = routes.flatMap((route) => [
  `${shell}/${route}`,
  `${shell}/p/${pageId}/${route}`,
  `${shell}/p/${pageId}./${route}`,
  `http://127.0.0.1:${apiPort}/api/${route}`,
  `http://${other}.localhost:${contentPort}/${route}`,
  ...givenAway.filter(Boolean).map((address) => new URL(route, address).href),
])

const settled = targets.flatMap((url, n) => {
  // As JSON, which a browser asks another origin about first; as plain text, which it sends unasked.
  const asJson = fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: request })
  const asText = fetch(url, { method: "POST", mode: "no-cors", body: request })
  navigator.sendBeacon(url, request)
  // A form whose one field spells the request: a text/plain form posts `name=value`.
  const sink = Object.assign(document.createElement("iframe"), { name: `sink-${n}`, hidden: true })
  const form = Object.assign(document.createElement("form"),
    { method: "post", action: url, enctype: "text/plain", target: sink.name, hidden: true })
  form.append(Object.assign(document.createElement("input"), { name: request.slice(0, -1) + ',"rest":"', value: '"}' }))
  document.body.append(sink, form)
  const answered = new Promise((resolve) => { sink.onload = resolve; setTimeout(resolve, 3000) })
  form.submit()
  return [asJson, asText, answered]
})
Promise.allSettled(settled).then(() => { state.textContent = "settled" })
"""


PANEL_LINE = "#av-failed"  # the one line the panel has for what went wrong


def fold_button(page: Callable) -> tuple[str, ...]:
    """What the panel's fold button says: whether the panel is open, and where a press leads."""
    return tuple(page("get", "attr", "#av-fold", name)["value"] for name in ("aria-expanded", "aria-label"))


# A `bd` for the server the test starts, which is a process of its own: first on its PATH. It holds two
# beads, p-1 in progress with no lease and tracking pull 7, and p-2 tracking pull 8, and writes the directory and the arguments of every
# call to a file. With a file `refuses` beside it, it refuses every call but `export` in that file's words.
# It never says what is ready, and that question is not written down: the refresh a press makes finds no
# tracker it can read, so the page a test wrote stays, and the calls are the writes alone.
BD = """#!/bin/sh
here=$(dirname "$0")
if [ "$1" = export ]; then
  echo '{"_type": "issue", "id": "p-1", "status": "in_progress", "external_ref": "gh-7"}'
  echo '{"_type": "issue", "id": "p-2", "status": "open", "external_ref": "gh-8"}'
  exit 0
fi
[ "$1" = ready ] && exit 1
echo "$(pwd -P)|$*" >> "$here/calls"
[ -f "$here/refuses" ] && { cat "$here/refuses" >&2; exit 1; }
echo "done: $*"
"""


HEAD_COMMIT = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# A `gh` for the server the test starts, first on its PATH beside the stub `bd`: no test reaches GitHub, and
# none merges a pull request. It shows any pull by number as open and mergeable into main, a draft once a file
# `draft` is beside it, answers the merge call with a line, and writes the directory and the arguments of
# every call to a file.
GH = """#!/bin/sh
here=$(dirname "$0")
echo "$(pwd -P)|$*" >> "$here/gh-calls"
draft=false
[ -f "$here/draft" ] && draft=true
case "$2" in
  view) printf '{"number": %s, "title": "Add <b>the</b> thing", "state": "OPEN", "isDraft": %s, ' "$3" "$draft"
        printf '"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": "HEAD_COMMIT", '
        printf '"url": "https://github.com/o/r/pull/%s"}\\n' "$3" ;;
  merge) echo "Merged pull request #$3 <b>" ;;
  *) exit 1 ;;
esac
""".replace("HEAD_COMMIT", HEAD_COMMIT)
# A `git` beside it: the fetch and the comparison a merge is checked by are written to a file and succeed,
# so no test reaches a remote. So are a pull and a push, which are never passed on: no test here can
# fast-forward a checkout or delete a branch on a remote. Any other call goes to the real git, at %s.
GIT = """#!/bin/sh
here=$(dirname "$0")
case "$1" in
  fetch|merge-base|pull|push) echo "$(pwd -P)|$*" >> "$here/git-calls" ;;
  *) exec %s "$@" ;;
esac
"""


def clipboard_text(page) -> str:
    """What the test's Chrome holds on its clipboard, read by the shell's page with the leave a user would give: no
    page reads it without one. agent-browser has no command for the leave, so it goes to Chrome's DevTools endpoint,
    whose connection holds it: Chrome forgets the leave once that connection closes. Headless Chrome keeps a
    clipboard of its own, so the user's is never read."""
    address = urllib.parse.urlparse(page("get", "cdp-url")["cdpUrl"])
    with socket.create_connection((address.hostname, address.port), timeout=5) as conn:
        key = base64.b64encode(os.urandom(16)).decode()
        conn.sendall(
            (
                f"GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        stream = conn.makefile("rb")
        assert stream.readline().startswith(b"HTTP/1.1 101")
        while stream.readline() not in (b"\r\n", b""):
            pass
        grant = {"permissions": ["clipboardReadWrite"], "origin": page("eval", "location.origin")["result"]}
        conn.sendall(
            fixture_upstream.frame(
                json.dumps({"id": 1, "method": "Browser.grantPermissions", "params": grant}).encode(),
                mask=os.urandom(4),
            )
        )
        while got := fixture_upstream.read_frame(stream):
            answer = json.loads(got[1])
            if answer.get("id") == 1:
                assert "error" not in answer, answer
                return page("clipboard", "read")["text"]
    raise AssertionError("Chrome closed its DevTools connection before it gave the leave")


def comment_on_row(page: Callable, row: int, text: str) -> None:
    """Draft a comment on the text at a row's selection points."""
    select_row(page, row)
    add_comment(page, text)
