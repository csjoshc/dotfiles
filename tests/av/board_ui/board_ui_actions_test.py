"""The drawer's action bar in a real Chrome driven by agent-browser: one press of a task's action
is one post, it shows while it runs, a refusal says why in the server's words, and a toast stays
until dismissed. The seeded board and the page come from this directory's conftest."""


import json
import threading
import time
from types import SimpleNamespace

import pytest
from avlib import views
from avlib.act import hooks, press
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_ui_support import (
    attr_of as _attr,
)
from board_ui_support import (
    busy as _busy,
)
from board_ui_support import (
    dispatch as _dispatch,
)
from board_ui_support import (
    focused as _focused,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    open_task as _open,
)
from board_ui_support import (
    refresh_repo as _refresh,
)
from board_ui_support import (
    register_owner as _owner,
)
from board_ui_support import (
    store_task as _task,
)
from board_ui_support import (
    text_of as _text,
)
from board_ui_support import (
    tip_of as _tip,
)
from board_ui_support import (
    toasts as _toasts,
)
from board_ui_support import (
    view_of as _view,
)
from board_waits import armed, gone, settled, shown, until
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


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


def _attach(repo, bead: str) -> str:
    """The attach command of a codex task, written from its run record."""
    run = repo.tracker.bd.beads[bead]["metadata"]
    return f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"


def _stale_start(seed, board_at):
    """The Ready task's drawer, with the task closed behind the page's back: a Start is refused."""
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    start = f"{drawer}-action-start"
    shown(page, start, "Start")
    assert repo.tracker.bd.run(["bd", "close", bead, "--reason", "done elsewhere"]) == 0
    return page, view, start


CLIPBOARD = "window.avCopied = null; Object.defineProperty(navigator.clipboard, 'writeText', { value: (text) => %s })"


def test_start_takes_one_press(board_at, seeded, posts):
    _owner()
    seed = seeded()
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    picker = f"{drawer}-harness"
    until(
        page,
        f"document.getElementById({json.dumps(picker)})?.options.length === 3",
        "the agents to pick from",
        seconds=30,
    )
    assert page("get", "value", f"#{picker}")["value"] == "codex"
    page("select", f"#{picker}", "devin")

    page("click", f"#{drawer}-action-start")
    until(
        page,
        f"((state) => ((task) => task && task.state !== 'ready')(state.tasks.find("
        f"(each) => each.uid === {json.dumps(view['uid'])})))(window.__board.getState())",
        "the task to leave Ready",
        seconds=30,
    )
    assert [(body["verb"], body["harness"]) for body in posts.made("/act")] == [("start", "devin")]
    assert repo.tracker.bd.beads[bead]["status"] == "in_progress"
    assert repo.tracker.bd.beads[bead]["metadata"]["av_harness"] == "devin"
    assert bead in seed.agents, "no agent was started"
    # Start left the bar with the task's state; the focus it held stayed in the bar.
    gone(page, f"{drawer}-action-start", "Start to leave the bar")
    assert _js(page, "document.activeElement?.className") == "action-bar"
    # Nothing opened on the way: no dialog of the board, and av's panel is still folded.
    assert _js(page, "window.__board.getState().dialog") is None
    assert _js(page, "document.querySelectorAll('[role=dialog]').length") == 0
    assert _js(page, "document.querySelector('#av-panel').getBoundingClientRect().width") < 100


def test_trust_and_start_takes_one_press(board_at, seeded, posts):
    _owner()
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
    _owner()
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
    seed = seeded(repos=1, tasks=1)
    _owner()
    page, seed = board_at()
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


def test_a_refused_press_says_why(board_at, seeded):
    _owner()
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
    seed = seeded(); page, view, drawer = _open(board_at, seed.task("working"))
    stop = f"{drawer}-action-stop"; wait_for(lambda: _in_page(page, stop), "Stop")
    page("click", f"#{stop}"); wait_for(lambda: _in_page(page, "confirm-stop-go"), "Confirm stop")  # guarded behind its confirm
    armed(page, "confirm-stop-go"); assert posts.made("/act") == []; posts.hold("/act"); page("click", "#confirm-stop-go")
    wait_for(lambda: _busy(page, "confirm-stop-go"), "the Confirm to show busy"); assert _text(page, "confirm-stop-go") == "Stopping…" and _focused(page) == "confirm-stop-go"
    settled(page); assert _busy(page, "confirm-stop-go") and _text(page, "confirm-stop-go") == "Stopping…"
    posts.release(); wait_for(lambda: _task(page, view["uid"], "task.state") == "stopped", "the task to stop")
    assert [body["verb"] for body in posts.made("/act")] == ["stop"]; wait_for(lambda: not _in_page(page, "confirm-stop-go"), "the Confirm to go once answered")


def test_an_unreachable_server_says_so(board_at, seeded, listeners):
    seed = seeded(); page, view, drawer = _open(board_at, seed.task("working"))
    stop = f"{drawer}-action-stop"; wait_for(lambda: _in_page(page, stop), "Stop"); listeners[1]()
    page("click", f"#{stop}"); wait_for(lambda: _in_page(page, "confirm-stop-go"), "Confirm stop"); armed(page, "confirm-stop-go"); page("click", "#confirm-stop-go")
    wait_for(lambda: _text(page, "confirm-stop-said") == "The server did not answer", "the unreachable server to be told"); assert _attr(page, "confirm-stop-said", "role") == "alert" and not _busy(page, "confirm-stop-go")  # told in its dialog, still confirmable
    assert _in_page(page, "confirm-stop-go") and _task(page, view["uid"], "task.state") == "working"


def test_a_toast_stays_until_dismissed(board_at, seeded, posts):
    _owner()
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
        """The git calls a diff page is written from, answered as a branch with one change."""
        if argv[:3] == ["git", "merge-base", "HEAD"]:
            return 0, "0123abc\n"
        if argv[:3] == ["git", "rev-parse", "--verify"]:
            return 0, "0123abc\n"
        if argv[:4] == ["git", "ls-files", "--others", "--exclude-standard"]:
            return 0, ""
        if "--no-ext-diff" in argv:
            return 0, change
        return run(cwd, argv, timeout)

    monkeypatch.setattr(press, "call", git)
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
    assert [action["verb"] for action in actions] == ["reply", "diff", "open", "terminal", "stop", "cancel"]
    offs = [action for action in actions if action["disabled"]]
    assert [action["verb"] for action in offs] == ["open", "terminal"]
    off = offs[0]
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")

    for action in actions:
        button = f"{drawer}-action-{action['verb']}"
        expected = action["disabled"] or action["tip"]
        assert _tip(page, button) == expected, action["verb"]
        # A printed reason is described by the text beside the button; otherwise the tip is.
        described = _attr(page, button, "aria-description") or _js(
            page, f"document.getElementById('{button}-reason')?.textContent"
        )
        assert described == expected, action["verb"]
    assert _attr(page, f"{drawer}-action-terminal", "aria-disabled") == "true"
    assert _js(page, f"document.getElementById('{drawer}-action-terminal').disabled") is False
    # One filled button at most, and the bar prints only the off button's reason beside the labels.
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions [data-variant=primary]').length") == 1
    shown = _js(
        page,
        f"(() => {{ const bar = document.getElementById('{drawer}-actions').cloneNode(true);"
        " bar.querySelectorAll('select, [aria-hidden=true], [role=status]').forEach((el) => el.remove());"
        " return [bar.querySelectorAll('p').length, bar.textContent]; })()",
    )
    assert shown[0] == 0
    assert off["disabled"] in shown[1]
    assert all(action["label"] in shown[1] for action in actions)
    # No mark beside a button: the button is the one place its tip opens from.
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions .action-info, #{drawer}-actions [id$=-info]').length") == 0
    settled(page)
    assert posts.made("/act") == [] and _task(page, view["uid"], "task.state") == "working"


def test_an_agent_that_is_not_installed_is_disabled(board_at, seeded):
    _owner()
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
    assert len(view["actions"]) == 6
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


def test_open_during_turn_hands_off_one_writer(board_at, seeded, posts, tmp_path):
    """Open on a task mid-turn: the board hands the session off (its agent released, the marker
    recorded) and only then launches the attach link it answered with - one writer at a time.
    Copy attach command stays beside it as the fallback."""
    from avlib import attach
    from avlib.acp import supervisor

    seed = seeded()
    bead = seed.task("working")
    page, view, drawer = _open(board_at, bead)
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _in_page(page, f"{drawer}-action-open"), "the Open button")
    assert "Open" in _text(page, f"{drawer}-action-open")
    assert "Copy attach command" in _text(page, f"{drawer}-action-terminal")
    page("screenshot", str(tmp_path / "open-held.png")); assert (tmp_path / "open-held.png").stat().st_size > 0
    # First launch blocked (stub answers no window): the hand-off still lands; the press must say so.
    _js(page, "window.avOpened=[]; window.open=(url)=>{window.avOpened.push(url); return null;}")

    page("click", f"#{drawer}-action-open")
    # The hand-off lands first: marker cut (a turn was running) and this server holds no agent.
    meta = lambda: seed.repos[0].tracker.bd.beads[bead]["metadata"]
    wait_for(lambda: meta().get("av_terminal") == "cut", "the hand-off marker to be recorded")
    run = meta()
    wait_for(lambda: _js(page, "window.avOpened?.length") == 1, "the attach link to launch")
    asked = attach.parse(_js(page, "window.avOpened[0]"))
    assert isinstance(asked, attach.Attach), asked
    assert (asked.cwd, asked.harness, asked.session, asked.prompt) == (
        run["av_worktree"], "codex", run["av_session"], "continue"), asked
    assert not supervisor.holds(run["av_session"])
    assert [body["verb"] for body in posts.made("/act")] == ["open"]
    # Nothing launched, and the refusal says why with the fallback named: a toast in the page's words.
    wait_for(lambda: any("blocked" in said and "Copy attach command" in said for said in _toasts(page)), "the blocked-launch toast")
    # A re-press answers the same link (the hand-off is already on record); this launch goes through.
    _js(page, "window.open=(url)=>{window.avOpened.push(url); return {};}")
    _refresh(seed.repos[0])
    page("click", f"#{drawer}-action-open")
    wait_for(lambda: _js(page, "window.avOpened?.length") == 2, "the second launch")
    assert _js(page, "window.avOpened[1]") == _js(page, "window.avOpened[0]")
    assert [body["verb"] for body in posts.made("/act")] == ["open", "open"]
    wait_for(lambda: "Handed to a terminal" in _text(page, f"{drawer}-handoff"), "the hand-off chip to show")
    page("screenshot", str(tmp_path / "open-handed.png")); assert (tmp_path / "open-handed.png").stat().st_size > 0


def test_press_confirms_inline(board_at, seeded, posts):
    """A successful press confirms inline in the bar, in the server's sentence, with no toast."""
    seed = seeded(); bead = seed.task("cancelled"); page, view, drawer = _open(board_at, bead); reopen = f"{drawer}-action-reopen"
    wait_for(lambda: _in_page(page, reopen), "Reopen"); page("click", f"#{reopen}")
    wait_for(lambda: _task(page, view["uid"], "task.state") == "ready", "the task to reopen"); wait_for(lambda: "is open again" in _text(page, f"{drawer}-actions"), "the press's confirmation inline")
    assert [body["verb"] for body in posts.made("/act")] == ["reopen"] and not _toasts(page)


def test_done_reopen_roundtrip(board_at, seeded, posts):
    """Done offers Reopen, and the press round-trips through the reopen verb back to open."""
    seed = seeded(); bead = seed.task("done"); repo = next(each for each in seed.repos if bead in each.tracker.bd.beads); page, view, drawer = _open(board_at, bead)
    assert view["state"] == "done" and [a["verb"] for a in view["actions"]] == ["reopen"]
    reopen = f"{drawer}-action-reopen"; wait_for(lambda: _in_page(page, reopen), "Reopen on a Done task")
    page("click", f"#{reopen}"); wait_for(lambda: _task(page, view["uid"], "task.state") == "ready", "the Done task to show Ready"); wait_for(lambda: "is open again" in _text(page, f"{drawer}-actions"), "the reopen to confirm inline")
    assert [body["verb"] for body in posts.made("/act")] == ["reopen"] and repo.tracker.bd.beads[bead]["status"] == "open"
