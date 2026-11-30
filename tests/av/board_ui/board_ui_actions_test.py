"""The drawer's action bar, the permission card and the toasts in a real Chrome driven by
agent-browser: one press of a task's action is one post, it shows while it runs, and a refusal says
why in the server's words. A starting state is reached through the address or an id of the frame.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
import threading
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from avlib import acp, act, board, views
from avlib.board import joined, stream
from avlib.routes import shell
from board_waits import armed, settled
from browser_support import wait_for
from fake_acp import FakeAgent

ALLOWED = {"outcome": {"outcome": "selected", "optionId": "yes"}}
DENIED = {"outcome": {"outcome": "selected", "optionId": "no"}}


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, stream.looked])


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
    acp.listen(stream.activity)
    yield
    acp.listen(None)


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
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _refresh(repo) -> None:
    board.refresh(repo.project)
    stream.watched(repo.project)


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


def test_start_says_when_it_trusts_a_folder(board_at, seeded, posts):
    """Before any press the button reads the words the board gives the verb its press will post:
    Trust and start, its tip naming the folder, for an agent that asks to trust the folder first,
    and Start for one that does not."""
    seed = seeded()
    repo = seed.repos[0]
    folder = str(repo.project)
    # devin asks to trust the folder first; codex, the tasks' own agent, does not.
    seed.host.rows["devin"].offer = {"folder": folder}
    # A task whose own agent is devin: the board offers it Trust and start, in the server's words.
    other = repo.tracker.bd.create("Run the importer on devin")
    assert repo.tracker.bd.run(["bd", "update", other, "--set-metadata", "av_harness=devin"]) == 0
    _refresh(repo)
    bead = seed.task("ready")
    words = {action["verb"]: action for task in (bead, other) for action in _view(task)["actions"]}
    assert {"start", "trust_start"} <= set(words)
    page, view, drawer = _open(board_at, bead)
    assert view["primary"] == "start"
    button, picker = f"{drawer}-action-start", f"{drawer}-harness"
    label = lambda: _js(page, f"document.querySelector('#{button} .action-label').textContent")  # noqa: E731
    wait_for(lambda: _js(page, f"document.getElementById('{picker}')?.options.length") == 3, "the agents to pick from")
    assert page("get", "value", f"#{picker}")["value"] == "codex"
    assert label() == "Start" and _tip(page, button) == words["start"]["tip"]

    page("select", f"#{picker}", "devin")
    wait_for(lambda: label() == words["trust_start"]["label"], "the button to say it trusts a folder", seconds=5)
    assert label() == "Trust and start"
    said = _tip(page, button)
    assert said == f"{words['trust_start']['tip']}\n{folder}"
    assert _attr(page, button, "aria-description") == said
    # An agent that asks no trust: Start again, and no folder in its tip.
    page("select", f"#{picker}", "g-omp")
    wait_for(lambda: label() == "Start", "the button to read Start again")
    assert _tip(page, button) == words["start"]["tip"]
    # All of it was read: nothing was posted yet. The press then posts the verb the button named.
    assert posts.made("/act") == []
    page("select", f"#{picker}", "devin")
    wait_for(lambda: label() == "Trust and start", "the button to say it trusts a folder")
    page("click", f"#{button}")
    wait_for(lambda: _task(page, view["uid"], "task.state") not in (None, "ready"), "the task to leave Ready")
    assert posts.made("/act") == [
        {"repo": view["repo"], "bead": bead, "verb": "trust_start", "harness": "devin", "folder": folder}
    ]


def test_start_names_the_verb_its_press_posts(board_at, seeded, posts):
    """The button's words come from the plan itself: on a board where no task offers Trust and
    start, picking an agent that asks to trust a folder still names the verb the press will post."""
    page, seed = board_at(repos=1, tasks=1)
    folder = str(seed.repos[0].project)
    seed.host.rows["devin"].offer = {"folder": folder}
    _refresh(seed.repos[0])
    [task] = views.snapshot(joined.gather())["tasks"]
    drawer = f"drawer-{task['short']}"
    _dispatch(page, {"type": "openDrawer", "uid": task["uid"]})
    button, picker = f"{drawer}-action-start", f"{drawer}-harness"
    label = lambda: _js(page, f"document.querySelector('#{button} .action-label').textContent")  # noqa: E731
    wait_for(lambda: _js(page, f"document.getElementById('{picker}')?.options.length") == 3, "the agents to pick from")

    page("select", f"#{picker}", "devin")
    wait_for(lambda: label() == "Trust and start", "the button to name the trusting verb")
    said = _tip(page, button)
    assert said.endswith(f"\n{folder}") and "trust" in said.lower()
    page("click", f"#{button}")
    wait_for(lambda: posts.made("/act"), "the press to reach the server")
    assert posts.made("/act") == [
        {"repo": task["repo"], "bead": task["id"], "verb": "trust_start", "harness": "devin", "folder": folder}
    ]


def test_the_cards_start_names_the_verb_its_press_posts(board_at, posts):
    """The card's own Start names the verb its press posts too: the task's own agent cannot start
    here, the plan's first is one that asks to trust the folder, so the button reads Trust and
    start — not Start, which a press would not post."""
    page, seed = board_at(repos=1, tasks=1)
    repo = seed.repos[0]
    folder = str(repo.project)
    # The task's own agent cannot start here; the plan's first asks to trust the folder first.
    seed.host.rows["codex"].why = "no codex here"
    seed.host.rows["devin"].offer = {"folder": folder}
    _refresh(repo)
    [task] = views.snapshot(joined.gather())["tasks"]
    assert task["primary"] == "start"

    page("hover", f"#card-{task['short']}")
    button = f"card-{task['short']}-action-start"
    wait_for(lambda: _in_page(page, button), "the card's action")
    wait_for(lambda: _text(page, button) == "Trust and start", "the button to name the trusting verb")

    page("click", f"#{button}")
    wait_for(lambda: posts.made("/act"), "the press to reach the server")
    assert posts.made("/act") == [
        {"repo": task["repo"], "bead": task["id"], "verb": "trust_start", "harness": "devin", "folder": folder}
    ]


def test_a_double_press_posts_once(board_at, posts):
    page, seed = board_at(repos=1, tasks=2)
    first, second = views.snapshot(joined.gather())["tasks"]
    posts.hold("/act")

    # The drawer's button, pressed twice in one turn of the page.
    _dispatch(page, {"type": "openDrawer", "uid": first["uid"]})
    start = f"drawer-{first['short']}-action-start"
    wait_for(lambda: _in_page(page, start), "Start")
    _js(page, f"(() => {{ const el = document.getElementById('{start}'); el.click(); el.click(); return 1; }})()")
    wait_for(lambda: posts.made("/act"), "the press to reach the server")
    # And the card's hover button, the same way.
    _dispatch(page, {"type": "closeDrawer"})
    # The closed drawer hands its focus back to the first card, whose summary opens under it and
    # over the card below: Esc closes that summary first, as a pointer moving off it would.
    wait_for(lambda: _in_page(page, f"summary-{first['short']}"), "the first card's summary")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"summary-{first['short']}"), "the first card's summary to close")
    page("hover", f"#card-{second['short']}")
    hover = f"card-{second['short']}-action-start"
    wait_for(lambda: _in_page(page, hover), "the card's Start")
    _js(page, f"(() => {{ const el = document.getElementById('{hover}'); el.click(); el.click(); return 1; }})()")
    wait_for(lambda: len(posts.made("/act")) == 2, "the second task's press to reach the server")
    settled(page)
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
    settled(page)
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


CLIPBOARD = "window.avCopied = null; Object.defineProperty(navigator.clipboard, 'writeText', { value: (text) => %s })"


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
    change = (
        "diff --git a/lib/thing.py b/lib/thing.py\n--- a/lib/thing.py\n+++ b/lib/thing.py\n@@ -1 +1 @@\n-old\n+new\n"
    )

    def git(cwd, argv, timeout):
        """The two git calls a diff page is written from, answered as a branch with one change."""
        if argv[:3] == ["git", "merge-base", "HEAD"]:
            return 0, "0123abc\n"
        if "--no-ext-diff" in argv:
            return 0, change
        return run(cwd, argv, timeout)

    monkeypatch.setattr(act.press, "call", git)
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
    settled(page)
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
    settled(page)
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


def _unfenced(shown: str) -> str:
    """What the server's `shown` holds between its two fence lines: the request itself."""
    first, *lines, last = shown.split("\n")
    assert first == last and len(first) >= 3 and set(first) == {"`"}, shown
    return "\n".join(lines)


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
    assert _shown(page, drawer) == _unfenced(view["request"]["shown"]) == "rm -rf build"
    assert view["request"]["wants"] in _text(page, f"{drawer}-permission")
    assert view["agent"]["label"] in _text(page, f"{drawer}-permission")
    assert _js(page, f"document.querySelector('#{drawer}-action-allow .action-label').textContent") == "Allow once"

    armed(page, f"{drawer}-action-allow")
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

    armed(page, f"{drawer}-action-deny")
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
    assert view["request"]["allow"] == "" and view["request"]["note"] == views.ONLY_ALWAYS
    wait_for(lambda: _in_page(page, f"{drawer}-action-deny"), "the permission card")
    assert not _in_page(page, f"{drawer}-action-allow")
    assert views.ONLY_ALWAYS in _text(page, f"{drawer}-permission")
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
    assert _text(page, block) == _unfenced(view["request"]["shown"]) == command
    high, held, overflow = _js(
        page,
        f"(() => {{ const el = document.getElementById('{block}');"
        " return [el.scrollHeight, el.clientHeight, getComputedStyle(el).overflowY]; })()",
    )
    assert high > held and overflow == "auto", "the block does not scroll"
    part = _js(
        page,
        f"(() => {{ const el = document.getElementById('{drawer}-permission'); return [el.scrollWidth, el.clientWidth]; }})()",
    )
    assert part[0] <= part[1], "a long command made the card wider than the drawer"


def test_the_card_shows_no_fences(board_at, seeded):
    seed = seeded()
    # A command with backticks of its own: the server's fence around it is then longer than three.
    command = "echo ```three``` && echo `one`\ngit status"
    tool = {
        "toolCallId": "t7",
        "title": "Echo the marks",
        "kind": "execute",
        "rawInput": {"command": command, "cwd": "/tmp"},
    }
    bead = _asking(seed, tool=tool)
    page, view, drawer = _open(board_at, bead, "permission")
    shown = view["request"]["shown"]
    assert shown.split("\n")[0] == shown.split("\n")[-1] == "````"
    block = f"{drawer}-permission-shown"
    wait_for(lambda: _in_page(page, block), "the permission card")
    # One code block that holds the request and nothing else: the command, then the rest of its input.
    drawn = _js(
        page,
        f"(() => {{ const el = document.getElementById('{block}');"
        " return [el.tagName, [...el.children].map((child) => child.tagName), el.textContent]; })()",
    )
    assert [line for line in drawn[2].split("\n") if line and set(line) == {"`"}] == [], "a line of backticks is drawn"
    assert drawn == ["PRE", ["CODE"], _unfenced(shown)]
    assert drawn[2].startswith(command + "\n\n") and '"cwd": "/tmp"' in drawn[2]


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
    fake.tool = {
        "toolCallId": "t3",
        "title": "Prune the archive",
        "kind": "execute",
        "rawInput": {"command": "git gc --prune=now"},
    }
    second = fake._request(fake.process)
    seed.until(
        "the second request is open", lambda: second in acp._TASKS[(acp.project_key(repo.project), bead)].requests
    )
    assert act.step(repo.project, "deny", bead, request=str(first)).done
    wait_for(lambda: "git gc --prune=now" in _shown(page, drawer), "the second request to take the card")
    assert "rm -rf build" not in _shown(page, drawer)

    armed(page, f"{drawer}-action-allow")
    page("click", f"#{drawer}-action-allow")
    wait_for(lambda: fake.answer_to(second), "the second request to be answered")
    assert fake.answer_to(second) == ALLOWED and fake.answer_to(first) == DENIED
    assert [body["request"] for body in posts.made("/act")] == [str(second)]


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


def test_a_guard_tells_a_dropped_press(board_at, seeded, posts):
    """While the card's guard holds, Allow once and Deny say they are off and look it, and a press
    posts nothing: when the card first shows, and when a new request takes the card under the
    focus, which the card then says in words. After the guard one press answers once."""
    seed = seeded()
    bead, repo = _asking(seed), seed.repos[0]
    view, fake = _view(bead), seed.agents[bead]
    [first] = fake.asked
    page, _ = board_at()
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the board")
    drawer = f"drawer-{view['short']}"
    allow, deny, changed = f"{drawer}-action-allow", f"{drawer}-action-deny", f"{drawer}-permission-changed"
    early = EARLY_PRESS.replace("ALLOW", allow).replace("DENY", deny).replace("CHANGED", changed)

    # The card just shown: a press that lands on Allow once the moment it is drawn.
    _js(page, early.replace("WHEN", "true"))
    _dispatch(page, {"type": "openDrawer", "uid": view["uid"], "part": "permission"})
    seen = wait_for(lambda: _js(page, "window.avSeen"), "the early press")
    assert seen["off"] == ["true", "true"] and seen["dashed"] == ["dashed", "dashed"], seen
    assert seen["changed"] is None, "a first request is no changed one"
    # Off, not disabled: both still take the focus. The guard over, neither says it is off.
    assert _js(page, f"['{allow}', '{deny}'].map((id) => document.getElementById(id).disabled)") == [False, False]
    wait_for(
        lambda: _attr(page, allow, "aria-disabled") is None and _attr(page, deny, "aria-disabled") is None,
        "the guard to end",
    )
    settled(page)
    assert posts.made("/act") == [] and fake.answer_to(first) is None

    # A new request takes the card while the focus is on Allow once: the press made there is dropped.
    page("focus", f"#{allow}")
    _js(
        page,
        early.replace("WHEN", f"document.getElementById('{drawer}-permission-shown')?.textContent.includes('git gc')"),
    )
    second = _second_request(seed, bead)
    assert act.step(repo.project, "deny", bead, request=str(first)).done
    seen = wait_for(lambda: _js(page, "window.avSeen"), "the press under the new request")
    assert seen["off"] == ["true", "true"] and seen["dashed"] == ["dashed", "dashed"], seen
    assert seen["focus"] == allow, "the new request took the focus off the button"
    said = wait_for(lambda: _text(page, changed), "the card to say the request changed")
    assert "changed" in said and _attr(page, changed, "role") == "alert"
    wait_for(
        lambda: _attr(page, allow, "aria-disabled") is None and _attr(page, deny, "aria-disabled") is None,
        "the guard to end",
    )
    settled(page)
    assert posts.made("/act") == [] and fake.answer_to(second) is None
    assert _focused(page) == allow and _text(page, changed) == said

    # The guard over, one press answers the request the card shows, once.
    page("press", "Enter")
    wait_for(lambda: fake.answer_to(second), "the second request to be answered")
    assert fake.answer_to(second) == ALLOWED
    assert posts.made("/act") == [{"repo": view["repo"], "bead": bead, "verb": "allow", "request": str(second)}]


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


def test_when_is_the_requests_own(board_at, seeded, heard):
    seed = seeded()
    bead, repo = _asking(seed), seed.repos[0]
    [first] = seed.agents[bead].asked
    page, _, drawer = _open(board_at, bead, "permission")
    when = lambda: _js(page, f"document.querySelector('#{drawer}-permission time')?.dateTime ?? null")  # noqa: E731
    asked = _asked_at(repo, bead, "Delete the build folder")
    wait_for(lambda: when() == asked, "the first request's time")

    # A second request, a second of the clock later: the card still shows the first, and its time.
    _a_second_after(asked)
    _second_request(seed, bead)
    later = _asked_at(repo, bead, "Prune the archive")
    assert later > asked
    told = f"window.__board.getState().activity[{json.dumps(_view(bead)['uid'])}]?.some((entry) => entry.text === 'Prune the archive')"
    wait_for(lambda: _js(page, told), "the page to hear of the second request")
    assert "rm -rf build" in _shown(page, drawer) and when() == asked

    # The first answered, another second later: the card shows the second, with the time it was asked.
    _a_second_after(later)
    assert act.step(repo.project, "deny", bead, request=str(first)).done
    wait_for(lambda: "git gc --prune=now" in _shown(page, drawer), "the second request to take the card")
    wait_for(lambda: when() == later, "the second request's time", seconds=5)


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
    settled(page)
    assert posts.made("/act") == [] and fake.answer_to(asked) is None
    assert not _busy(page, allow)

    # The same button, pressed once the card has been there to read, answers.
    armed(page, allow)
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
        (
            asking,
            [
                "action-diff",
                "action-terminal",
                "action-stop",
                "action-cancel",
                "permission-shown",
                "action-allow",
                "action-deny",
            ],
        ),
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


@pytest.mark.parametrize("width", [375, 1280])
def test_a_tip_never_takes_another_buttons_press(board_at, seeded, posts, width):
    """The pointer rests on each button of the bar until its tip shows, then moves to the next
    button and presses. No tip lies over another button of the bar or takes a pointer event, a tip
    is gone once the pointer left its own button, and the press runs the next button's action once."""
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    page("set", "viewport", str(width), "800")
    verbs = [action["verb"] for action in view["actions"]]
    assert verbs == ["reply", "diff", "terminal", "stop", "cancel"]
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")
    # Each press's answer is held, so the bar keeps its buttons while the pointer goes round it.
    posts.hold("/act")
    posts.hold("/diff")
    centre = "(() => {{ const at = document.getElementById('{0}').getBoundingClientRect();"
    centre += " return [Math.round(at.left + at.width / 2), Math.round(at.top + at.height / 2)]; }})()"
    _js(page, EVERY_FRAME)
    # Cancel's dialog covers the bar, so Cancel is pressed last: the round starts with the pointer on it.
    for rested, pressed in zip([verbs[-1], *verbs[:-1]], verbs, strict=True):
        resting, pressing = f"{drawer}-action-{rested}", f"{drawer}-action-{pressed}"
        # A Reply scrolled the drawer to its box, and the pointer lies where it last pressed: the
        # bar is brought back, and the pointer comes to the button from outside it.
        _js(page, f"document.getElementById('{drawer}-actions').scrollIntoView()")
        page("mouse", "move", "1", "1")
        page("hover", f"#{resting}")
        box = _resting_box(page, f"{resting}-tip")
        where = (width, rested, pressed, box)
        assert _covered(page, resting, box) == [], where
        assert box["takes"] == "none", where

        # The pointer goes to the next button in steps, as a hand moves it, and presses there.
        (x0, y0), (x1, y1) = (_js(page, centre.format(button)) for button in (resting, pressing))
        for step in range(1, 5):
            page("mouse", "move", str(x0 + (x1 - x0) * step // 4), str(y0 + (y1 - y0) * step // 4))
        wait_for(
            lambda resting=resting: not _in_page(page, f"{resting}-tip"), f"the tip of {rested} to close", seconds=5
        )
        under = f"document.getElementById('{pressing}').contains(document.elementFromPoint({x1}, {y1}))"
        assert _js(page, under), where
        after = {verb: _ran(page, posts, verb) + (verb == pressed) for verb in verbs}
        page("mouse", "down")
        page("mouse", "up")
        wait_for(lambda pressed=pressed: _ran(page, posts, pressed), f"the press on {pressed} to run it")
        settled(page)
        assert {verb: _ran(page, posts, verb) for verb in verbs} == after, where
    assert {verb: _ran(page, posts, verb) for verb in verbs} == dict.fromkeys(verbs, 1)
    assert _js(page, "window.avOver") == [], "a tip lay over another button for a frame"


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
            assert _covered(page, button, box) == [], where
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
    " .permission-wants, .permission-who, .permission-shown, .permission-changed, .permission-note,"
    " .toast-said, .toast-close"
)


def test_every_text_keeps_its_contrast(board_at, seeded):
    """In the dark and the light theme, 4.5:1 for each text of the bar, the card and a toast, in
    each state a button has: filled, plain, off, running, and with its tip open."""
    seed = seeded()
    bead = _asking(seed, options=[{"optionId": "no", "name": "Reject", "kind": "reject_once"}])
    page, _, drawer = _open(board_at, bead)
    ready = _view(seed.task("ready"))
    wait_for(lambda: _in_page(page, f"{drawer}-action-deny"), "the permission card")
    # A second request takes the card, which then says that the request changed.
    [first] = seed.agents[bead].asked
    _second_request(seed, bead)
    assert act.step(seed.repos[0].project, "deny", bead, request=str(first)).done
    wait_for(lambda: _in_page(page, f"{drawer}-permission-changed"), "the card to say the request changed")
    view = _view(bead)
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
        shown = {"action-tip", "toast-said", "permission-note", "permission-changed", "action-busy"}
        assert len(found) >= 20 and shown <= kinds, found
        low += [f"{theme} {name} {ratio:.2f}" for name, ratio in found if ratio < 4.5]
        page("mouse", "move", "1", "1")
        wait_for(lambda: not _in_page(page, f"{drawer}-action-start-tip"), "the tip to close")
    assert low == [], low
