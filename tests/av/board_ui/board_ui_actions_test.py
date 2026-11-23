"""The drawer's action bar, the permission card and the toasts in a real Chrome driven by
agent-browser: one press of a task's action is one post, it shows while it runs, and a refusal says
why in the server's words. A starting state is reached through the address or an id of the frame.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from avlib import acp, act, board, views
from avlib.routes import board_events, board_repos, shell
from browser_support import AGENT_BROWSER, wait_for
from fake_acp import FakeAgent

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# How long the permission card's buttons take no press after the card shows, in seconds.
GUARD = 0.6
ALLOWED = {"outcome": {"outcome": "selected", "optionId": "yes"}}
DENIED = {"outcome": {"outcome": "selected", "optionId": "no"}}


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])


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


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def _task(page, uid: str, read: str = "task"):
    """The store's view of the task `uid`, or a value read of it: `task` names the view."""
    find = f"state.tasks.find((each) => each.uid === {json.dumps(uid)})"
    return _js(page, f"((state) => ((task) => task && {read})({find}))(window.__board.getState())")


def _dispatch(page, action: dict) -> None:
    _js(page, f"window.__board.dispatch({json.dumps(action)})")


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(board_repos.gather())["tasks"] if view["id"] == bead)


def _refresh(repo) -> None:
    board.refresh(repo.project)
    board_events.watched(repo.project)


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


def test_trust_and_start_takes_one_press(board_at, seeded, posts):
    seed = seeded()
    bead, repo = seed.task("ready"), seed.repos[0]
    seed.host.rows["codex"].offer = {"folder": str(repo.project)}
    _refresh(repo)
    page, view, drawer = _open(board_at, bead)
    assert view["primary"] == "trust_start"
    button = f"{drawer}-action-trust_start"
    wait_for(lambda: _in_page(page, button), "Trust and start")
    assert _js(page, f"document.querySelector('#{button} .action-label').textContent") == "Trust and start"
    assert _attr(page, button, "data-variant") == "primary"
    wait_for(lambda: _js(page, f"document.getElementById('{drawer}-harness')?.options.length") == 3, "the agents")

    page("click", f"#{button}")
    wait_for(lambda: _task(page, view["uid"], "task.state") not in (None, "ready"), "the task to leave Ready")
    assert posts.made("/act") == [
        {"repo": view["repo"], "bead": bead, "verb": "trust_start", "harness": "codex", "folder": str(repo.project)}
    ]
    assert bead in seed.agents, "no agent was started"
    assert _js(page, "window.__board.getState().dialog") is None


def test_a_double_press_posts_once(board_at, posts):
    page, seed = board_at(repos=1, tasks=2)
    first, second = views.snapshot(board_repos.gather())["tasks"]
    posts.hold("/act")

    # The drawer's button, pressed twice in one turn of the page.
    _dispatch(page, {"type": "openDrawer", "uid": first["uid"]})
    start = f"drawer-{first['short']}-action-start"
    wait_for(lambda: _in_page(page, start), "Start")
    _js(page, f"(() => {{ const el = document.getElementById('{start}'); el.click(); el.click(); return 1; }})()")
    wait_for(lambda: posts.made("/act"), "the press to reach the server")
    # And the card's hover button, the same way.
    _dispatch(page, {"type": "closeDrawer"})
    page("hover", f"#card-{second['short']}")
    hover = f"card-{second['short']}-action-start"
    wait_for(lambda: _in_page(page, hover), "the card's Start")
    _js(page, f"(() => {{ const el = document.getElementById('{hover}'); el.click(); el.click(); return 1; }})()")
    wait_for(lambda: len(posts.made("/act")) == 2, "the second task's press to reach the server")
    time.sleep(0.5)
    posts.release()

    wait_for(
        lambda: all(_task(page, view["uid"], "task.state") != "ready" for view in (first, second)), "both to start"
    )
    assert [body["bead"] for body in posts.made("/act")] == [first["id"], second["id"]]


def test_a_refused_press_says_why(board_at, seeded):
    seed = seeded()
    page, view, start = _stale_start(seed, board_at)

    page("click", f"#{start}")
    said = wait_for(lambda: _toasts(page), "the refusal's toast")
    # The server's own sentence, whole, and as an alert.
    assert said == [f"{view['id']} is Done now; Start is not one of its actions"]
    assert _js(page, "document.querySelector('#toasts .toast').getAttribute('role')") == "alert"
    assert not _busy(page, start)
    # The page moved nothing by itself; the card goes where the server says once the server says it.
    assert _task(page, view["uid"], "task.state") == "ready"
    _refresh(seed.repos[0])
    wait_for(lambda: _task(page, view["uid"], "task.state") == "done", "the server's state to reach the page")


def test_a_pressed_button_shows_it_is_running(board_at, seeded, posts):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    stop = f"{drawer}-action-stop"
    wait_for(lambda: _in_page(page, stop), "Stop")
    posts.hold("/act")

    page("click", f"#{stop}")
    wait_for(lambda: _busy(page, stop), "the button to show busy")
    label = f"document.querySelector('#{stop} .action-label').textContent"
    assert _js(page, label) == "Stop"
    assert "running" in _text(page, stop), "a pending press says so in words"
    assert _focused(page) == stop, "the pending button lost the focus"
    time.sleep(0.5)
    assert _busy(page, stop) and _js(page, label) == "Stop"

    posts.release()
    wait_for(lambda: _task(page, view["uid"], "task.state") == "stopped", "the task to stop")
    assert [body["verb"] for body in posts.made("/act")] == ["stop"]
    assert _attr(page, stop, "aria-busy") is None


def test_an_unreachable_server_says_so(board_at, seeded, listeners):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    stop = f"{drawer}-action-stop"
    wait_for(lambda: _in_page(page, stop), "Stop")
    listeners[1]()

    page("click", f"#{stop}")
    said = wait_for(lambda: _toasts(page), "the toast")
    assert said == ["The server did not answer"]
    assert not _busy(page, stop)
    assert _task(page, view["uid"], "task.state") == "working"


def test_a_toast_stays_until_dismissed(board_at, seeded, posts):
    seed = seeded()
    page, _, start = _stale_start(seed, board_at)

    page("click", f"#{start}")
    wait_for(lambda: _toasts(page), "the refusal's toast")
    time.sleep(2.5)
    assert len(_toasts(page)) == 1, "the toast left by itself"
    page("click", "#toasts .toast-close")
    wait_for(lambda: not _toasts(page), "the closed toast to go")
    assert _focused(page) not in ("BODY", "none"), "closing the toast dropped the focus"

    # Pressing the refused button again takes its toast away at the press.
    page("click", f"#{start}")
    wait_for(lambda: _toasts(page), "the second refusal's toast")
    posts.hold("/act")
    page("click", f"#{start}")
    wait_for(lambda: not _toasts(page), "the toast to go at the press")
    posts.release()
    wait_for(lambda: len(_toasts(page)) == 1, "the new refusal")


def test_release_returns_a_claim_to_ready(board_at, seeded, posts):
    seed = seeded()
    bead, repo = seed.task("held"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    assert view["label"] == "Claimed outside the board"

    page("click", f"#{drawer}-action-release")
    wait_for(lambda: _task(page, view["uid"], "task.state") == "ready", "the task to show Ready")
    assert [body["verb"] for body in posts.made("/act")] == ["release"]
    assert repo.tracker.bd.beads[bead]["status"] == "open"
    assert _js(page, f"document.getElementById('card-{view['short']}').closest('.col').dataset.col") == "todo"
    assert not _toasts(page)


CLIPBOARD = (
    "window.avCopied = null;"
    " Object.defineProperty(navigator.clipboard, 'writeText', { value: (text) => %s })"
)


def _attach(repo, bead: str) -> str:
    """The attach command of a codex task, written from its run record."""
    run = repo.tracker.bd.beads[bead]["metadata"]
    return f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"


def test_copy_attach_command_fills_the_clipboard(board_at, seeded):
    seed = seeded()
    bead, repo = seed.task("working"), seed.repos[0]
    page, _, drawer = _open(board_at, bead)
    copy = f"{drawer}-action-terminal"
    wait_for(lambda: _in_page(page, copy), "Copy attach command")
    _js(page, CLIPBOARD % "{ window.avCopied = text; return Promise.resolve(); }")

    page("click", f"#{copy}")
    wait_for(lambda: _js(page, "window.avCopied"), "the command to reach the clipboard")
    assert _js(page, "window.avCopied") == _attach(repo, bead)
    wait_for(lambda: "Copied" in _text(page, f"{drawer}-actions"), "Copied to show")
    assert not _toasts(page)


def test_a_refused_clipboard_shows_the_command(board_at, seeded):
    seed = seeded()
    bead, repo = seed.task("working"), seed.repos[0]
    page, _, drawer = _open(board_at, bead)
    copy = f"{drawer}-action-terminal"
    wait_for(lambda: _in_page(page, copy), "Copy attach command")
    _js(page, CLIPBOARD % "Promise.reject(new DOMException('no', 'NotAllowedError'))")

    page("click", f"#{copy}")
    [said] = wait_for(lambda: _toasts(page), "the toast")
    assert _attach(repo, bead) in said
    assert "Copied" not in _text(page, f"{drawer}-actions")


def test_view_changes_opens_a_new_tab(board_at, seeded, monkeypatch):
    seed = seeded()
    run = seed.host.run
    change = "diff --git a/lib/thing.py b/lib/thing.py\n--- a/lib/thing.py\n+++ b/lib/thing.py\n@@ -1 +1 @@\n-old\n+new\n"

    def git(cwd, argv, timeout):
        """The two git calls a diff page is written from, answered as a branch with one change."""
        if argv[:3] == ["git", "merge-base", "HEAD"]:
            return 0, "0123abc\n"
        if "--no-ext-diff" in argv:
            return 0, change
        return run(cwd, argv, timeout)

    monkeypatch.setattr(act.press, "_run", git)
    page, view, drawer = _open(board_at, seed.task("working"))
    diff = f"{drawer}-action-diff"
    wait_for(lambda: _in_page(page, diff), "View changes")
    _js(page, "window.avKept = 'kept'")
    board_url = page("get", "url")["url"]
    count = len(page("tab", "list")["tabs"])

    page("click", f"#{diff}")
    wait_for(lambda: len(page("tab", "list")["tabs"]) == count + 1, "the diff page's tab")
    [opened] = [tab for tab in page("tab", "list")["tabs"] if tab["url"] != board_url and "/p/" in tab["url"]]
    # The board's own tab is where it was: the same address, the same page, its drawer still open.
    [kept] = [tab for tab in page("tab", "list")["tabs"] if tab["url"] == board_url]
    page("tab", "close", opened["tabId"])
    page("tab", kept["tabId"])
    assert _js(page, "window.avKept") == "kept"
    assert _in_page(page, drawer) and not _toasts(page)


def test_an_action_the_client_does_not_know_is_still_a_button(board_at, seeded, posts):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("ready"))
    wait_for(lambda: _task(page, view["uid"]), "the board to load")
    # A verb of a later plan, with markup in its words: the words are text, never elements.
    added = {"verb": "pick_up", "label": "Pick <b>up</b>", "primary": False, "disabled": "", "tip": "Takes <i>it</i>."}
    _dispatch(page, {"type": "task", "payload": {"task": view | {"actions": [*view["actions"], added]}}})
    button = f"{drawer}-action-pick_up"
    wait_for(lambda: _in_page(page, button), "the unknown action's button")
    assert _js(page, f"document.querySelector('#{button} .action-label').textContent") == "Pick <b>up</b>"
    assert _tip(page, button) == "Takes <i>it</i>."
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions :is(b, i)').length") == 0

    page("click", f"#{button}")
    wait_for(lambda: posts.made("/act"), "the press to reach the server")
    assert posts.made("/act") == [{"repo": view["repo"], "bead": view["id"], "verb": "pick_up"}]
    # The server knows no such step yet, and says so: its sentence is the toast's text.
    [said] = wait_for(lambda: _toasts(page), "the server's refusal")
    assert said.startswith("a step is one of:")
    _dispatch(page, {"type": "settled", "uid": view["uid"], "verb": "x", "said": "<img src=x> refused", "done": False})
    wait_for(lambda: "<img src=x> refused" in _toasts(page), "the refusal with markup in it")
    assert _js(page, "document.querySelectorAll('#toasts img').length") == 0


def test_actions_explain_themselves_only_in_tooltips(board_at, seeded, posts):
    seed = seeded()
    # Codex with no command that continues a conversation: Copy attach command is offered disabled.
    seed.host.rows["codex"].resume = None
    _refresh(seed.repos[0])
    page, view, drawer = _open(board_at, seed.task("working"))
    actions = view["actions"]
    assert [action["verb"] for action in actions] == ["reply", "diff", "terminal", "stop", "cancel"]
    [off] = [action for action in actions if action["disabled"]]
    assert off["verb"] == "terminal"
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")

    for action in actions:
        button = f"{drawer}-action-{action['verb']}"
        assert _tip(page, button) == (action["disabled"] or action["tip"]), action["verb"]
        assert _attr(page, button, "aria-description") == (action["disabled"] or action["tip"]), action["verb"]
    assert _attr(page, f"{drawer}-action-terminal", "aria-disabled") == "true"
    assert _js(page, f"document.getElementById('{drawer}-action-terminal').disabled") is False
    # One filled button at most, and nothing printed in the bar but the buttons' own labels.
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions [data-variant=primary]').length") == 1
    shown = _js(
        page,
        f"(() => {{ const bar = document.getElementById('{drawer}-actions').cloneNode(true);"
        " bar.querySelectorAll('select, [aria-hidden=true], [role=status]').forEach((el) => el.remove());"
        " return [bar.querySelectorAll('p').length, bar.textContent]; })()",
    )
    assert shown == [0, "".join(action["label"] for action in actions)]
    # A press on a button's (i) shows the tip and presses nothing.
    page("click", f"#{drawer}-action-stop-info")
    wait_for(lambda: _text(page, f"{drawer}-action-stop-tip"), "the tip to show at a press of the (i)")
    time.sleep(0.3)
    assert posts.made("/act") == [] and _task(page, view["uid"], "task.state") == "working"


def test_an_agent_that_is_not_installed_is_disabled(board_at, seeded):
    seed = seeded()
    seed.host.rows["devin"].why = "devin is not installed"
    page, _, drawer = _open(board_at, seed.task("ready"))
    options = f"[...document.getElementById('{drawer}-harness').options].map((o) => [o.value, o.disabled, o.text])"
    wait_for(lambda: len(_js(page, options)) == 3, "the agents to pick from")
    assert _js(page, options) == [
        ["codex", False, "codex"],
        ["devin", True, "devin: devin is not installed"],
        ["g-omp", False, "g-omp"],
    ]
    assert page("get", "value", f"#{drawer}-harness")["value"] == "codex"
    assert _attr(page, f"{drawer}-action-start", "aria-disabled") is None


def test_start_is_off_when_no_agent_is_installed(board_at, seeded, posts):
    seed = seeded()
    for name, row in seed.host.rows.items():
        row.why = f"{name} is not installed"
    page, _, drawer = _open(board_at, seed.task("ready"))
    start = f"{drawer}-action-start"
    wait_for(lambda: _attr(page, start, "aria-disabled") == "true", "Start to be off")
    said = _tip(page, start)
    assert "No agent is installed" in said and "codex is not installed" in said
    assert _attr(page, start, "aria-description") == said
    # Still a stop of the keyboard, and a press of it posts nothing.
    assert _js(page, f"document.getElementById('{start}').tabIndex") == 0
    page("click", f"#{start}")
    time.sleep(0.5)
    assert posts.made("/act") == []


def test_the_action_bar_wraps_and_never_scrolls(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    page("set", "viewport", "900", "700")
    assert len(view["actions"]) == 5
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")
    measure = (
        f"(() => {{ const bar = document.querySelector('#{drawer}-actions .action-bar');"
        " const box = bar.getBoundingClientRect(); const part = bar.parentElement;"
        " const buttons = [...bar.querySelectorAll('button')].map((el) => el.getBoundingClientRect());"
        " return { wide: document.getElementById('" + drawer + "').getBoundingClientRect().width,"
        " rows: new Set(buttons.map((b) => Math.round(b.top))).size,"
        " inside: buttons.every((b) => b.left >= box.left - 1 && b.right <= box.right + 1),"
        " overflow: getComputedStyle(bar).overflowX, bar: [bar.scrollWidth, bar.clientWidth],"
        " part: [part.scrollWidth, part.clientWidth] }; })()"
    )
    found = _js(page, measure)
    assert found["wide"] == pytest.approx(360, abs=2), "the drawer is not at its narrowest"
    assert found["rows"] > 1 and found["inside"], found
    assert found["overflow"] == "visible" and found["bar"][0] <= found["bar"][1], found
    assert found["part"][0] <= found["part"][1], found

    # A label of one long word wraps inside its button: the bar's part is no wider for it.
    long = {"verb": "long", "label": "W" * 90, "primary": False, "disabled": "", "tip": "A long word."}
    _dispatch(page, {"type": "task", "payload": {"task": view | {"actions": [*view["actions"], long]}}})
    wait_for(lambda: _in_page(page, f"{drawer}-action-long"), "the long action")
    found = _js(page, measure)
    assert found["inside"] and found["part"][0] <= found["part"][1], found


# The permission card.


def _shown(page, drawer: str) -> str:
    return _text(page, f"{drawer}-permission-shown")


def test_answer_opens_the_card_and_allow_once_answers_it(board_at, seeded, posts):
    seed = seeded()
    bead = _asking(seed)
    view, fake = _view(bead), seed.agents[bead]
    [asked] = fake.asked
    assert view["primary"] == "answer" and view["request"]["id"] == asked
    page, _ = board_at()
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")

    page("hover", f"#{card}")
    wait_for(lambda: _in_page(page, f"{card}-action-answer"), "the card's Answer")
    page("click", f"#{card}-action-answer")
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{drawer}-action-allow"), "the permission card")
    # The drawer is scrolled to the card: its top is inside the drawer's own box.
    top, box_top, box_bottom = _js(
        page,
        f"(() => {{ const box = document.querySelector('.board-drawer').getBoundingClientRect();"
        f" return [document.getElementById('{drawer}-permission').getBoundingClientRect().top, box.top, box.bottom]; }})()",
    )
    assert box_top - 1 <= top < box_bottom
    assert _shown(page, drawer) == view["request"]["shown"] and "rm -rf build" in _shown(page, drawer)
    assert view["request"]["wants"] in _text(page, f"{drawer}-permission")
    assert view["agent"]["label"] in _text(page, f"{drawer}-permission")
    assert _js(page, f"document.querySelector('#{drawer}-action-allow .action-label').textContent") == "Allow once"

    time.sleep(GUARD + 0.2)
    page("click", f"#{drawer}-action-allow")
    wait_for(lambda: fake.answer_to(asked), "the agent to be answered")
    assert fake.answer_to(asked) == ALLOWED
    assert posts.made("/act") == [{"repo": view["repo"], "bead": bead, "verb": "allow", "request": str(asked)}]


def test_deny_answers_the_request(board_at, seeded, posts):
    seed = seeded()
    bead = _asking(seed)
    fake = seed.agents[bead]
    [asked] = fake.asked
    page, view, drawer = _open(board_at, bead, "permission")
    wait_for(lambda: _in_page(page, f"{drawer}-action-deny"), "the permission card")

    time.sleep(GUARD + 0.2)
    page("click", f"#{drawer}-action-deny")
    wait_for(lambda: fake.answer_to(asked), "the agent to be answered")
    assert fake.answer_to(asked) == DENIED
    assert posts.made("/act") == [{"repo": view["repo"], "bead": bead, "verb": "deny", "request": str(asked)}]
    wait_for(lambda: not _in_page(page, f"{drawer}-action-deny"), "the card to go")
    assert not _in_page(page, f"{drawer}-permission-shown")
    assert _focused(page) not in ("BODY", "none"), "the card took the focus away with it"


def test_without_allow_once_the_card_offers_only_deny(board_at, seeded):
    seed = seeded()
    options = [
        {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    ]
    bead = _asking(seed, options=options)
    page, view, drawer = _open(board_at, bead, "permission")
    assert view["request"]["allow"] == "" and view["request"]["note"] == board.ONLY_ALWAYS
    wait_for(lambda: _in_page(page, f"{drawer}-action-deny"), "the permission card")
    assert not _in_page(page, f"{drawer}-action-allow")
    assert board.ONLY_ALWAYS in _text(page, f"{drawer}-permission")
    assert _js(page, f"document.querySelectorAll('#{drawer}-permission button').length") == 1


def test_the_whole_command_is_shown(board_at, seeded):
    seed = seeded()
    lines = [f"step-{n:02d} " + "x" * 42 for n in range(40)]
    command = "\n".join(lines)
    assert len(command) == 2039
    tool = {"toolCallId": "t9", "title": "Run the long script", "kind": "execute", "rawInput": {"command": command}}
    bead = _asking(seed, tool=tool)
    page, view, drawer = _open(board_at, bead, "permission")
    block = f"{drawer}-permission-shown"
    wait_for(lambda: _in_page(page, block), "the permission card")
    assert _text(page, block) == view["request"]["shown"]
    assert all(line in _text(page, block) for line in lines)
    high, held, overflow = _js(
        page,
        f"(() => {{ const el = document.getElementById('{block}');"
        " return [el.scrollHeight, el.clientHeight, getComputedStyle(el).overflowY]; })()",
    )
    assert high > held and overflow == "auto", "the block does not scroll"
    part = _js(page, f"(() => {{ const el = document.getElementById('{drawer}-permission'); return [el.scrollWidth, el.clientWidth]; }})()")
    assert part[0] <= part[1], "a long command made the card wider than the drawer"


def test_a_withdrawn_request_takes_its_card_away(board_at, seeded):
    seed = seeded()
    bead = _asking(seed)
    page, _, drawer = _open(board_at, bead, "permission")
    wait_for(lambda: _in_page(page, f"{drawer}-permission-shown"), "the permission card")

    # The agent's turn ends with the request open: the request is withdrawn with it.
    seed.agents[bead].release()
    wait_for(lambda: not _in_page(page, f"{drawer}-permission-shown"), "the card to go")
    assert not _in_page(page, f"{drawer}-action-allow") and not _in_page(page, f"{drawer}-action-deny")
    assert _in_page(page, f"{drawer}-permission"), "the drawer's part is the drawer's to keep"


def test_a_new_request_replaces_the_card(board_at, seeded, posts):
    seed = seeded()
    bead, repo = _asking(seed), seed.repos[0]
    fake = seed.agents[bead]
    [first] = fake.asked
    page, view, drawer = _open(board_at, bead, "permission")
    wait_for(lambda: "rm -rf build" in _shown(page, drawer), "the first request")

    # A second request, then the first one answered elsewhere: the agent now waits on the second.
    fake.tool = {"toolCallId": "t3", "title": "Prune the archive", "kind": "execute", "rawInput": {"command": "git gc --prune=now"}}
    second = fake._request(fake.process)
    seed.until("the second request is open", lambda: second in acp._TASKS[(acp._key(repo.project), bead)].requests)
    assert act.step(repo.project, "deny", bead, request=str(first)).done
    wait_for(lambda: "git gc --prune=now" in _shown(page, drawer), "the second request to take the card")
    assert "rm -rf build" not in _shown(page, drawer)

    time.sleep(GUARD + 0.2)
    page("click", f"#{drawer}-action-allow")
    wait_for(lambda: fake.answer_to(second), "the second request to be answered")
    assert fake.answer_to(second) == ALLOWED and fake.answer_to(first) == DENIED
    assert [body["request"] for body in posts.made("/act")] == [str(second)]


def test_allow_ignores_a_click_already_on_its_way(board_at, seeded, posts):
    seed = seeded()
    bead = _asking(seed)
    view, fake = _view(bead), seed.agents[bead]
    [asked] = fake.asked
    page, _ = board_at()
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the board")
    allow = f"drawer-{view['short']}-action-allow"
    # A click that lands on Allow once the moment the card is drawn.
    _js(
        page,
        "(() => { window.avClicked = 0; new MutationObserver(() => {"
        f" const el = document.getElementById('{allow}');"
        " if (el && !window.avClicked) { window.avClicked = 1; el.click(); } })"
        ".observe(document.body, { childList: true, subtree: true }); return 1; })()",
    )
    _dispatch(page, {"type": "openDrawer", "uid": view["uid"], "part": "permission"})
    wait_for(lambda: _js(page, "window.avClicked") == 1, "the early click")
    time.sleep(1)
    assert posts.made("/act") == [] and fake.answer_to(asked) is None
    assert not _busy(page, allow)

    # The same button, pressed once the card has been there to read, answers.
    page("click", f"#{allow}")
    wait_for(lambda: fake.answer_to(asked), "the agent to be answered")
    assert fake.answer_to(asked) == ALLOWED


def test_allow_and_deny_live_only_in_the_card(board_at, seeded):
    seed = seeded()
    bead = _asking(seed)
    page, view, drawer = _open(board_at, bead, "permission")
    assert {"allow", "deny"} <= {action["verb"] for action in view["actions"]}
    wait_for(lambda: _in_page(page, f"{drawer}-action-allow"), "the permission card")
    for verb in ("allow", "deny"):
        where = _js(
            page,
            f"[...document.querySelectorAll('[id=\"{drawer}-action-{verb}\"]')].map((el) =>"
            f" [Boolean(el.closest('#{drawer}-permission')), Boolean(el.closest('#{drawer}-actions'))])",
        )
        assert where == [[True, False]], verb
    # The bar draws the rest, each once; no id is in the page twice.
    for action in view["actions"]:
        assert _in_page(page, f"{drawer}-action-{action['verb']}"), action["verb"]
    repeated = _js(
        page,
        "(() => { const ids = [...document.querySelectorAll('[id]')].map((el) => el.id);"
        " return ids.filter((id, at) => ids.indexOf(id) !== at); })()",
    )
    assert repeated == []


# What binds every component of the board: the keyboard, the tips' place, the contrast.


def _walk(page, key: str, presses: int) -> list[str]:
    """Real presses of `key`: where the focus rests after each."""
    stops = []
    for _ in range(presses):
        page("press", key)
        stops.append(_focused(page))
    return stops


def test_tab_walks_the_actions_and_leaves_them(board_at, seeded):
    seed = seeded()
    asking = _asking(seed)
    for bead, expected in (
        (seed.task("ready"), ["action-start", "harness", "action-cancel"]),
        (asking, ["action-diff", "action-terminal", "action-stop", "action-cancel", "permission-shown", "action-allow", "action-deny"]),
    ):
        page, _, drawer = _open(board_at, bead)
        mine = [f"{drawer}-{name}" for name in expected]
        wait_for(lambda page=page, last=mine[-1]: _in_page(page, last), f"{bead}'s controls")
        page("focus", f"#{drawer}-close")
        forward = _walk(page, "Tab", len(mine) + 1)
        assert forward[:-1] == mine, forward
        assert forward[-1] not in (*mine, "BODY", "none"), f"Tab did not leave the controls: {forward}"
        back = _walk(page, "Shift+Tab", len(mine) + 1)
        assert back == [*mine[::-1], f"{drawer}-close"], back

    # A button the keyboard focused shows its tip; Esc hides the tip and closes nothing else.
    first = f"{drawer}-action-diff"
    page("press", "Tab")
    wait_for(lambda: _in_page(page, f"{first}-tip"), "the focused button's tip")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"{first}-tip"), "the tip to hide")
    assert _in_page(page, drawer) and _focused(page) == first


def _resting_box(page, tip: str) -> dict:
    """The tip's box once two reads a frame apart agree, with the window's size and whether the
    element at the box's centre is the tip itself."""
    read = (
        "new Promise((done) => requestAnimationFrame(() => {"
        f" const tip = document.getElementById({json.dumps(tip)});"
        " if (!tip) return done(null);"
        " const box = tip.getBoundingClientRect();"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " done({ left: box.left, top: box.top, right: box.right, bottom: box.bottom,"
        " wide: document.documentElement.clientWidth, high: document.documentElement.clientHeight,"
        " onTop: tip.contains(at) }); }))"
    )
    seen: list = []

    def rests():
        seen.append(_js(page, read))
        return seen[-1] if len(seen) > 1 and seen[-1] is not None and seen[-1] == seen[-2] else None

    return wait_for(rests, f"{tip} to rest")


@pytest.mark.parametrize("width", [375, 1280])
def test_a_tip_lies_inside_the_window(board_at, seeded, width):
    """At a phone's width and a desktop's, each action's tip opened with the pointer and with the
    keyboard: its box lies wholly inside the window, nothing is drawn over it, and it adds no
    sideways scroll."""
    seed = seeded()
    bead = _asking(seed)
    page, view, drawer = _open(board_at, bead)
    page("set", "viewport", str(width), "800")
    buttons = [f"{drawer}-action-{action['verb']}" for action in view["actions"]]
    wait_for(lambda: all(_in_page(page, button) for button in buttons), "the buttons")
    scroll = "[document.querySelector('.board-drawer').scrollWidth, document.documentElement.scrollWidth]"
    idle = _js(page, scroll)
    for button in buttons:
        for how in ("pointer", "keys"):
            if how == "pointer":
                page("hover", f"#{button}")
            else:
                page("focus", f"#{drawer}-close")
                _js(page, f"document.getElementById('{button}').scrollIntoView({{ block: 'center' }})")
                page("press", "Tab")
                while _focused(page) != button:
                    page("press", "Tab")
            box = _resting_box(page, f"{button}-tip")
            where = (button, how, box)
            assert box["right"] > box["left"] and box["bottom"] > box["top"], where
            assert box["left"] >= 0 and box["right"] <= box["wide"], where
            assert box["top"] >= 0 and box["bottom"] <= box["high"], where
            assert box["onTop"], where
            assert _js(page, scroll) == idle, where
            page("mouse", "move", "1", "1")
            _js(page, "document.activeElement?.blur()")
            wait_for(lambda button=button: not _in_page(page, f"{button}-tip"), f"the tip of {button} to close")


# Every text the three components draw, with the colour behind it, read as the page paints them:
# a colour is drawn on a canvas, so one written as a mix is measured as what it comes to.
CONTRAST = """(() => {
  const ink = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (colour) => {
    ink.clearRect(0, 0, 1, 1);
    ink.fillStyle = colour;
    ink.fillRect(0, 0, 1, 1);
    return [...ink.getImageData(0, 0, 1, 1).data];
  };
  const behind = (el) => {
    for (let at = el; at; at = at.parentElement) {
      const [r, g, b, a] = rgba(getComputedStyle(at).backgroundColor);
      if (a === 255) return [r, g, b];
    }
    return rgba(getComputedStyle(document.documentElement).backgroundColor).slice(0, 3);
  };
  const lum = (rgb) => {
    const [r, g, b] = rgb.map((c) => c / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const texts = [...document.querySelectorAll(SELECTOR)].filter((el) => el.checkVisibility());
  return texts.map((el) => {
    const [fg, bg] = [lum(rgba(getComputedStyle(el).color).slice(0, 3)), lum(behind(el))];
    const name = el.className + ":" + el.textContent.slice(0, 16);
    return [name, (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)];
  });
})()"""
TEXTS = (
    ".action-label, .action-busy, .action-info, .action-harness, .action-tip,"
    " .permission-wants, .permission-who, .permission-shown, .permission-note, .toast-said, .toast-close"
)


def test_every_text_keeps_its_contrast(board_at, seeded):
    """In the dark and the light theme, 4.5:1 for each text of the bar, the card and a toast, in
    each state a button has: filled, plain, off, running, and with its tip open."""
    seed = seeded()
    bead = _asking(seed, options=[{"optionId": "no", "name": "Reject", "kind": "reject_once"}])
    page, view, drawer = _open(board_at, bead)
    ready = _view(seed.task("ready"))
    wait_for(lambda: _in_page(page, f"{drawer}-action-deny"), "the permission card")
    # One drawer that holds every state at once: a filled Start with its select, a button that is
    # off, one that runs, the card with its note, and a toast.
    start = next(action for action in ready["actions"] if action["verb"] == "start")
    off = {"verb": "off", "label": "Copy attach command", "primary": False, "disabled": "It cannot.", "tip": "Copies."}
    _dispatch(page, {"type": "task", "payload": {"task": view | {"actions": [start, off, *view["actions"]]}}})
    _dispatch(page, {"type": "pending", "uid": view["uid"], "verb": "stop"})
    _dispatch(page, {"type": "settled", "uid": view["uid"], "verb": "x", "said": "Refused for the test", "done": False})
    wait_for(lambda: _busy(page, f"{drawer}-action-stop") and _toasts(page), "every state to show")
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        page("hover", f"#{drawer}-action-start")
        wait_for(lambda: _in_page(page, f"{drawer}-action-start-tip"), "a tip")
        found = _js(page, CONTRAST.replace("SELECTOR", json.dumps(TEXTS)))
        kinds = {kind for name, _ in found for kind in name.split(":")[0].split()}
        assert len(found) >= 20 and {"action-tip", "toast-said", "permission-note", "action-busy"} <= kinds, found
        low += [f"{theme} {name} {ratio:.2f}" for name, ratio in found if ratio < 4.5]
        page("mouse", "move", "1", "1")
        wait_for(lambda: not _in_page(page, f"{drawer}-action-start-tip"), "the tip to close")
    assert low == [], low
