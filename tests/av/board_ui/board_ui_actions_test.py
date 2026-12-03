"""The drawer's action bar, the permission card and the toasts in a real Chrome driven by
agent-browser: one press of a task's action is one post, it shows while it runs, and a refusal says
why in the server's words. A starting state is reached through the address or an id of the frame.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from avlib import acp, act, board
from avlib.routes import board_stream, shell
from board_ui_support import (
    attr_of as _attr,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for
from fake_acp import FakeAgent

ALLOWED = {"outcome": {"outcome": "selected", "optionId": "yes"}}
DENIED = {"outcome": {"outcome": "selected", "optionId": "no"}}


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


@pytest.fixture()
def posts():
    """What the page posts to the routes an action uses: `made(route)` is each body in order.
    `hold(route)` keeps that route's answers back until `release()`."""
    seen: list[tuple[str, dict]] = []
    held: set[str] = set()
    gate = threading.Event()
    routes = {route: shell._POSTS[route] for route in ("/act", "/diff", "/start-plan")}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            if route in held:
                gate.wait(30)
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route], hold=held.add, release=gate.set
        )
    finally:
        gate.set()
        shell._POSTS.update(routes)


@pytest.fixture()
def heard():
    """An agent's activity entries reach the page as they are made: `server.serve` sets the one
    listener that publishes them, which the listeners this file runs under leave unset."""
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


def _task(page, uid: str, read: str = "task"):
    """The store's view of the task `uid`, or a value read of it: `task` names the view."""
    find = f"state.tasks.find((each) => each.uid === {json.dumps(uid)})"
    return _js(page, f"((state) => ((task) => task && {read})({find}))(window.__board.getState())")


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in _tasks() if view["id"] == bead)


def _refresh(repo) -> None:
    board.refresh(repo.project)
    board_stream.watched(repo.project)


def _open(board_at, bead: str, part: str = ""):
    """Open `bead`'s drawer through the address: the page, the task's view and the drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}" + (f"&part={part}" if part else ""))
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return page, view, drawer


def _asking(seed, title: str = "ABANDON the archive prune", **made) -> str:
    """A task of the first repo whose agent asks a permission and holds its turn: its bead, once the
    agent waits. `made` makes the fake agent (its `tool`, its `options`)."""
    repo = seed.repos[0]
    bead = repo.tracker.bd.create(title)
    if made:
        seed.agents[bead] = FakeAgent(session=f"sess-{bead}", first_request=7001, **made)
    assert act.step(repo.project, "start", bead).done
    seed.until(f"{bead} asks", lambda: acp.held(repo.project).get(bead, {}).get("status") == "waiting")
    # The agent's change of status refreshes the board on its own thread: a second refresh here
    # would write the same file beside it.
    wait_for(lambda: _view(bead)["request"], f"the board to show what {bead} asks")
    return bead


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _busy(page, button: str) -> bool:
    return _attr(page, button, "aria-busy") == "true"


def _tip(page, button: str) -> str:
    """The text of `button`'s tooltip, opened with the pointer."""
    page("hover", f"#{button}")
    said = wait_for(lambda: _text(page, f"{button}-tip"), f"the tip of {button}")
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"{button}-tip"), f"the tip of {button} to close")
    return said


def _focused(page) -> str:
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def _stale_start(seed, board_at):
    """The Ready task's drawer, with the task closed behind the page's back: a Start is refused."""
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    start = f"{drawer}-action-start"
    wait_for(lambda: _in_page(page, start), "Start")
    assert repo.tracker.bd.run(["bd", "close", bead, "--reason", "done elsewhere"]) == 0
    return page, view, start


# The bar: one press, one post.


def test_start_takes_one_press(board_at, seeded, posts):
    seed = seeded()
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    picker = f"{drawer}-harness"
    wait_for(lambda: _js(page, f"document.getElementById('{picker}')?.options.length") == 3, "the agents to pick from")
    assert page("get", "value", f"#{picker}")["value"] == "codex"
    page("select", f"#{picker}", "devin")

    page("click", f"#{drawer}-action-start")
    wait_for(lambda: _task(page, view["uid"], "task.state") not in (None, "ready"), "the task to leave Ready")
    assert [(body["verb"], body["harness"]) for body in posts.made("/act")] == [("start", "devin")]
    assert repo.tracker.bd.beads[bead]["status"] == "in_progress"
    assert repo.tracker.bd.beads[bead]["metadata"]["av_harness"] == "devin"
    assert bead in seed.agents, "no agent was started"
    # Start left the bar with the task's state; the focus it held stayed in the bar.
    wait_for(lambda: not _in_page(page, f"{drawer}-action-start"), "Start to leave the bar")
    assert _js(page, "document.activeElement?.className") == "action-bar"
    # Nothing opened on the way: no dialog of the board, and av's panel is still folded.
    assert _js(page, "window.__board.getState().dialog") is None
    assert _js(page, "document.querySelectorAll('[role=dialog]').length") == 0
    assert _js(page, "document.querySelector('#av-panel').getBoundingClientRect().width") < 100
CLIPBOARD = "window.avCopied = null; Object.defineProperty(navigator.clipboard, 'writeText', { value: (text) => %s })"


def _attach(repo, bead: str) -> str:
    """The attach command of a codex task, written from its run record."""
    run = repo.tracker.bd.beads[bead]["metadata"]
    return f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"
def _shown(page, drawer: str) -> str:
    return _text(page, f"{drawer}-permission-shown")


def _unfenced(shown: str) -> str:
    """What the server's `shown` holds between its two fence lines: the request itself."""
    first, *lines, last = shown.split("\n")
    assert first == last and len(first) >= 3 and set(first) == {"`"}, shown
    return "\n".join(lines)
SECOND_TOOL = {
    "toolCallId": "t3",
    "title": "Prune the archive",
    "kind": "execute",
    "rawInput": {"command": "git gc --prune=now"},
}


def _second_request(seed, bead: str) -> int:
    """A second request of the asking agent, open beside its first: its id."""
    fake, repo = seed.agents[bead], seed.repos[0]
    fake.tool = SECOND_TOOL
    second = fake._request(fake.process)
    seed.until(
        "the second request is open", lambda: second in acp._TASKS[(acp.project_key(repo.project), bead)].requests
    )
    return second


# Run in the page the moment `WHEN` first holds, with `allow` and `deny` the card's two buttons: what
# each button says of itself then and what the card says changed, kept in window.avSeen, and one
# press of the button that holds the focus, or of Allow once. It takes the place of an earlier one.
EARLY_PRESS = (
    "(() => { window.avSeen = null; window.avWatch?.disconnect(); window.avWatch = new MutationObserver(() => {"
    " const allow = document.getElementById('ALLOW'), deny = document.getElementById('DENY');"
    " if (window.avSeen || !allow || !deny || !(WHEN)) return;"
    " window.avSeen = { off: [allow, deny].map((el) => el.getAttribute('aria-disabled')),"
    " dashed: [allow, deny].map((el) => getComputedStyle(el).borderTopStyle),"
    " changed: document.getElementById('CHANGED')?.textContent ?? null, focus: document.activeElement?.id };"
    " (allow.contains(document.activeElement) || deny.contains(document.activeElement) ? document.activeElement : allow).click(); });"
    " window.avWatch.observe(document.body, { childList: true, subtree: true, characterData: true }); return 1; })()"
)
def _asked_at(repo, bead: str, title: str) -> str:
    """When the agent's log says the request titled `title` was asked, as a `<time>` holds a moment."""
    [entry] = [e for e in acp.activity(repo.project, bead) if e["kind"] == "permission" and e["text"] == title]
    return datetime.fromisoformat(entry["at"]).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _a_second_after(stamp: str) -> None:
    """Wait until the clock the agent's log reads is past the second `stamp` names, so the next
    entry's time differs from it."""
    wait_for(
        lambda: datetime.now(UTC).replace(microsecond=0) > datetime.fromisoformat(stamp), "the clock's next second"
    )
def _walk(page, key: str, presses: int) -> list[str]:
    """Real presses of `key`: where the focus rests after each."""
    stops = []
    for _ in range(presses):
        page("press", key)
        stops.append(_focused(page))
    return stops
def _resting_box(page, tip: str) -> dict:
    """The tip's box once two reads a frame apart agree, with the window's size, whether the tip
    takes pointer events, and whether it is what is drawn at the box's centre. A tip takes none, and
    the page's hit test leaves such an element out: it is asked while the tip's layer takes them."""
    read = (
        "new Promise((done) => requestAnimationFrame(() => {"
        f" const tip = document.getElementById({json.dumps(tip)});"
        " if (!tip) return done(null);"
        " const box = tip.getBoundingClientRect();"
        " const layer = tip.parentElement, was = layer.style.pointerEvents;"
        " const takes = getComputedStyle(tip).pointerEvents;"
        " layer.style.pointerEvents = 'auto';"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " layer.style.pointerEvents = was;"
        " done({ left: box.left, top: box.top, right: box.right, bottom: box.bottom,"
        " wide: document.documentElement.clientWidth, high: document.documentElement.clientHeight,"
        " onTop: tip.contains(at), takes }); }))"
    )
    seen: list = []

    def rests():
        seen.append(_js(page, read))
        return seen[-1] if len(seen) > 1 and seen[-1] is not None and seen[-1] == seen[-2] else None

    return wait_for(rests, f"{tip} to rest")


def _covered(page, button: str, box: dict) -> list[str]:
    """The other buttons of `button`'s group, the bar's select among them, that `box` lies over."""
    return _js(
        page,
        f"(() => {{ const own = document.getElementById({json.dumps(button)}), box = {json.dumps(box)};"
        " return [...own.closest('.action-bar, .permission-answers').querySelectorAll('button, select')]"
        ".filter((el) => el !== own).filter((el) => { const at = el.getBoundingClientRect();"
        " return at.left < box.right && box.left < at.right && at.top < box.bottom && box.top < at.bottom; })"
        ".map((el) => el.id); })()",
    )


def _ran(page, posts, verb: str) -> int:
    """How often `verb`'s action has run: its posts, or for a verb that posts nothing whether the
    dialog or the part of the drawer it opens is open."""
    if verb == "cancel":
        return int(_js(page, "window.__board.getState().dialog?.name === 'cancel'"))
    if verb == "reply":
        return int(_js(page, "window.__board.getState().drawer?.part === 'reply'"))
    if verb == "diff":
        return len(posts.made("/diff"))
    return len([body for body in posts.made("/act") if body["verb"] == verb])


# Run in the page on every frame from then on: each tip that is drawn, with each other button of
# its group that its box lies over, kept in window.avOver.
EVERY_FRAME = (
    "(() => { window.avOver = []; const look = () => {"
    " for (const tip of document.querySelectorAll('.action-tip')) {"
    " const own = document.getElementById(tip.id.slice(0, -'-tip'.length)), box = tip.getBoundingClientRect();"
    " for (const el of own?.closest('.action-bar, .permission-answers').querySelectorAll('button, select') ?? []) {"
    " const at = el.getBoundingClientRect();"
    " if (el !== own && at.left < box.right && box.left < at.right && at.top < box.bottom && box.top < at.bottom)"
    " window.avOver.push([tip.id, el.id]); } }"
    " requestAnimationFrame(look); }; requestAnimationFrame(look); return 1; })()"
)
TEXTS = (
    ".action-label, .action-busy, .action-harness, .action-tip,"
    " .permission-wants, .permission-who, .permission-shown, .permission-changed, .permission-note,"
    " .toast-said, .toast-close"
)
