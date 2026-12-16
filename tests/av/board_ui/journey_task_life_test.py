"""A task's life on the assembled board, in a real Chrome driven by agent-browser: one task taken from
Ready to Done with its drawer open the whole way — Start, a command, a permission, a question, a
reply, a pull request and a merge with the passkey — then the other moves a user makes.
The page is driven as a user drives it and read as a user reads it; what the server did is counted beside it: the posts by route, the agent's answers, the seed's gh and the tracker. The agents are the seed's fakes
with turn scripts of this file, gh is the seed's host in memory, and
the passkey is the recorded fixtures'. The seeded board and the page come from this directory's
conftest; agent-browser and the runtime's packages or the file skips.
"""

import http.client
import json
import threading
import time
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import core, passkey, pulls, views
from avlib.acp import supervisor
from avlib.act import hooks, lifecycle
from avlib.act.landing import step
from avlib.board import joined, live
from avlib.board import state as board_state
from avlib.routes import board_stream, shell
from board_ui_support import attr_of as _attr
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import read
from board_ui_support import text_of as _text
from board_waits import armed, close_dialog, stop_now, until
from browser_support import make_fixtures, wait_for
from fake_acp import ASK_TOOL, FakeAgent

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
ALLOWED = {"outcome": {"outcome": "selected", "optionId": "yes"}}
COLUMNS = ("todo", "working", "needs_you", "in_review", "done")
COLUMN_COUNTS = (
    "Object.fromEntries([...document.querySelectorAll('.col-head')].map("
    "(el) => [el.dataset.col, Number(el.querySelector('.col-count').textContent)]))"
)
# The passkey window, kept from opening: each one the page asks for is recorded with its address,
# and is open until the test closes it.
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)
# What stays on the page for as long as it is not loaded again, and on the drawer for as long as its
# element is the one first drawn; and every toast the page shows from now on, kept by its words.
MARKS = """(() => {
  window.avStayed = "yes";
  document.querySelector(".drawer").avKept = "marked";
  window.avToasts = [];
  new MutationObserver(() => {
    for (const said of document.querySelectorAll("#toasts .toast-said")) window.avToasts.push(said.textContent);
  }).observe(document.getElementById("toasts"), { childList: true, subtree: true });
  return 1;
})()"""
# The script that stands in for the browser's Notification API: a recorder whose permission is
# granted. It goes in with an eval once the board is open: agent-browser 0.41 registers an init
# script on a session only at its first launch, so one handed to a later `open` never runs.
NOTIFICATIONS = """(() => {
  const shown = (window.__notifications = []);
  window.Notification = class {
    static permission = "granted";
    constructor(title, options = {}) {
      shown.push(Object.assign(this, { tag: String(options.tag ?? ""), closed: false }));
    }
    close() { this.closed = true; }
  };
})();"""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])
    supervisor.listen(board_stream.activity)
    yield
    supervisor.listen(None)


@pytest.fixture()
def posts():
    """Every post the page makes to a route of the board, in order: `made(route)` is that route's
    bodies, `verbs()` the verbs posted to /act, and `routes()` how many posts each route took."""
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


# Reading the page.


def _card_location(short: str) -> str:
    return (
        f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()"
    )


def _card(page, short: str) -> tuple | None:
    """Where the task's card sits and the state it carries, as (column, state); None while the page
    draws no card for it."""
    found = _js(page, _card_location(short))
    return tuple(found) if found else None


def _moves(page, short: str, column: str, state: str) -> None:
    """Wait for the task's card to sit in `column` carrying `state`."""
    until(
        page,
        f"(card => card?.[0] === {json.dumps(column)} && card[1] === {json.dumps(state)})"
        f"({_card_location(short)})",
        f"card-{short} to show {state} in {column}",
        seconds=30,
    )


def _counts(page) -> dict[str, int]:
    """The count each column's head reads."""
    return _js(page, COLUMN_COUNTS)


def _in_view(page, element_id: str) -> bool:
    """Whether the element lies inside the drawer's own box: read without scrolling the drawer."""
    return _js(
        page,
        f"(() => {{ const at = document.getElementById({json.dumps(element_id)}).getBoundingClientRect();"
        " const box = document.querySelector('.board-drawer').getBoundingClientRect();"
        " return at.top >= box.top && at.bottom <= box.bottom; })()",
    )


def _badge_expr() -> str:
    """The expression that reads the header's Needs you count, "" while it shows none."""
    return "document.querySelector('#header-needs-you .tool-count')?.textContent ?? ''"


def _badge(page) -> str:
    """What the header's Needs you count reads, "" while it shows none."""
    return _js(page, _badge_expr())


def _chip_expr(drawer: str) -> str:
    """The expression that reads the label the drawer's head shows for its task."""
    return f"document.querySelector('#{drawer}-head .drawer-chip')?.textContent ?? ''"


def _chip(page, drawer: str) -> str:
    """The label the drawer's head shows for its task."""
    return _js(page, _chip_expr(drawer))


def _buttons_expr(inside: str) -> str:
    """The expression that reads the action buttons inside one part of the drawer, in order: each
    one's words and whether it is the filled one."""
    return (
        f"[...document.querySelectorAll({json.dumps(inside + ' .action-button')})].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary'])"
    )


def _buttons(page, inside: str) -> list[list]:
    """The action buttons inside one part of the drawer, in order: each one's words and whether it
    is the filled one."""
    return _js(page, _buttons_expr(inside))


def _offers_expr(drawer: str) -> str:
    """The expression that reads the words of the action bar's buttons, in order."""
    return f"{_buttons_expr(f'#{drawer}-actions')}.map(([words]) => words)"


def _offers(page, drawer: str) -> list[str]:
    """The words of the action bar's buttons, in order."""
    return _js(page, _offers_expr(drawer))


def _filled(page, drawer: str) -> list[str]:
    """The words of the action bar's filled buttons."""
    return [words for words, filled in _buttons(page, f"#{drawer}-actions") if filled]


def _summary_contents(short: str) -> str:
    """What the card's open summary shows: its label, its activity line, its whole text, and the
    words of its button with the verb the button's id names ("" for both when it has none)."""
    return f"""(() => {{
          const box = document.getElementById({json.dumps("summary-" + short)});
          if (!box) return null;
          const said = (name) => box.querySelector(name)?.textContent ?? "";
          const button = box.querySelector(".summary-action");
          return {{ label: said(".summary-label"), line: said(".summary-line"), text: box.textContent,
                   verb: button ? button.id.split("-action-").pop() : "", words: button?.textContent ?? "" }};
        }})()"""


def _summary(page, short: str) -> dict | None:
    return _js(page, _summary_contents(short))


def _hover(page, short: str) -> dict:
    """Point at the task's card, scrolling the board to it first as a person does when the open
    drawer leaves no room for its column, and answer what its summary shows once it opens."""
    card = f"card-{short}"
    hovered = f"document.getElementById({json.dumps(card)})?.matches(':hover')"
    ready = f"({_summary_contents(short)}) ?? (({hovered}) ? null : 'retry')"
    what = f"the summary of {card}, with the pointer on it"

    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    deadline = time.monotonic() + 30

    def shown() -> dict | None:
        # A missed hover needs a real pointer move. A card under the pointer must open on its own.
        found = until(page, ready, what, seconds=max(0, deadline - time.monotonic()))
        if found == "retry":
            page("hover", f"#{card}")
            return None
        return found

    return wait_for(shown, what)


def _leave(page, short: str) -> None:
    """Take the pointer off the card and wait for its summary to close."""
    page("mouse", "move", "1", "1")
    until(
        page, f"document.getElementById({json.dumps('summary-' + short)}) === null",
        f"the summary of card-{short} to close", seconds=30,
    )


def _feed_lines(drawer: str, kind: str) -> str:
    """The expression that reads one kind of line in the drawer's activity feed."""
    lines = f'#{drawer}-activity .feed-line[data-kind="{kind}"]'
    return f"[...document.querySelectorAll({json.dumps(lines)})].map((el) => el.textContent)"


def _lines(page, drawer: str, kind: str) -> list[str]:
    """The text of each line of one kind the drawer's activity feed shows."""
    return _js(page, _feed_lines(drawer, kind))


def _in_feed(page, drawer: str, kind: str, text: str) -> None:
    """Wait for the feed to show `text` in a line of `kind`."""
    until(
        page,
        f"{_feed_lines(drawer, kind)}.some((line) => line.includes({json.dumps(text)}))",
        f"the feed to show {text!r}",
        seconds=30,
    )


def _waits_on(label: str, needed: dict) -> bool:
    """Whether a label says the task waits on `needed`: its short id when not all digits, else its
    whole id (so "north-2" is never read "2")."""
    short = needed["id"].removeprefix(needed["repo"] + "-")
    return label == f"Waiting on {needed['id'] if short.isdigit() else short}"


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _notified(page) -> list[dict]:
    """The notifications the page's recorder holds: each one's tag and whether it was closed."""
    return _js(page, "(window.__notifications ?? []).map((n) => ({ tag: n.tag, closed: n.closed }))")


# The seed, and what the server holds.


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _watched(repo) -> None:
    """One round of the board's watch on a repo: a refresh, as a watcher process leaves it, and the
    server's notice that its snapshot moved."""
    live.refresh(repo.project)
    board_stream.watched(repo.project)


def _scripted(seed, title: str, repo: int = 0, **made) -> tuple[str, FakeAgent]:
    """A new task in the seed's tracker whose agent, once started, is the fake made with `made`
    (its turn scripts, how it answers a start): the bead and the fake."""
    bead = seed.repos[repo].tracker.bd.create(title)
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", **made)
    return bead, fake


def _started(seed, bead: str, status: str, repo: int = 0) -> None:
    """Start the task's agent, as a press of Start does, and wait until the board shows the status
    its agent then holds."""
    project, shows = seed.repos[repo].project, board_state._AGENT_STATES[status]
    assert step(project, "start", bead).done
    seed.until(f"{bead} is {status}", lambda: supervisor.held(project).get(bead, {}).get("status") == status)

    def shown() -> bool:
        tasks = views.snapshot(joined.gather())["tasks"]
        return any(view["id"] == bead and view["state"] == shows for view in tasks)

    # The agent's change of status refreshes the board on its own thread: a refresh made here
    # beside it would write the same file.
    wait_for(shown, f"the board to show {bead} as {shows}")


def _holds(fake, process) -> str:
    """A turn that works until the test releases it, or until it is cancelled."""
    fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "on it"}})
    return fake.held()


def _gh_shows(seed, monkeypatch) -> None:
    """gh's view of one pull request, answered from the seed's host in memory: mergeable into main
    at HEAD, in the state the host holds it in."""

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)


def _owner() -> None:
    """Register the owner's passkey, the fixtures' test key."""
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def _merges(seed) -> list[list[str]]:
    """The merge calls that reached the seed's gh."""
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


# Driving the page.


def _board(board_at, fragment: str = "", unfold: bool = True):
    """Open the board in a window wide enough for five columns beside a drawer, and unfold Done:
    a card that reaches Done is then drawn there. An empty Done shows no fold press — pass
    unfold=False and call _unfold_done once a card lands. Answers the page."""
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    until(page, "document.querySelector('.col-head') !== null", "the board to load", seconds=30)
    if unfold:
        _unfold_done(page)
    return page


def _unfold_done(page) -> None:
    """Press Done's fold once it is drawn — it exists only while a card is hidden there, and
    the open drawer can sit over it, so the press goes through the page."""
    fold = until(page, "document.querySelector('.col-fold')?.id", "a card hidden in Done", seconds=30)
    _js(page, f"document.getElementById({json.dumps(fold)}).click()")
    until(page,
        f"document.getElementById({json.dumps(fold)})?.getAttribute('aria-expanded') === 'true'",
        "Done to unfold",
        seconds=30,
    )


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    card = f"card-{short}"
    until(page, f"document.getElementById({json.dumps(card)}) !== null", card, seconds=30)
    page("scrollintoview", f"#{card}")
    page("click", f"#{card}")
    drawer = f"drawer-{short}"
    until(
        page,
        f"document.getElementById({json.dumps(drawer + '-actions')}) !== null",
        f"{drawer} to open",
        seconds=30,
    )
    _leave(page, short)
    return drawer


def _use_passkey(page) -> None:
    """Answer the challenge of the passkey window the dialog opened last as that window posts it —
    under localhost on the shell port, from its own origin — with the owner's assertion. The window
    then closes, as the real one does."""
    address = until(
        page,
        "window.opened.at(-1)?.address",
        "the dialog to open the passkey window",
        seconds=30,
    )
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    assert len(ticket) == 43, address
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {
        "Host": host,
        "Content-Type": "application/json",
        "Origin": f"http://{host}",
        "Sec-Fetch-Site": "same-origin",
    }
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")


def _merge(page, drawer: str) -> None:
    """Press the drawer's Merge, read the dialog it opens, press Confirm merge and give the passkey
    in the window that asks for it."""
    _js(page, WINDOWS)
    page("click", f"#{drawer}-action-merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    _use_passkey(page)


def _close_dialog(page, name: str, said: str) -> None:
    """Wait for the dialog to say what the server answered, then close it with its one button."""
    until(
        page,
        f"(document.getElementById({json.dumps(f'confirm-{name}-said')})?.textContent ?? '')"
        f".includes({json.dumps(said)})",
        f"the {name} dialog to say {said!r}",
        seconds=30,
    )
    page("click", f"#confirm-{name}-keep")
    until(
        page,
        f"document.getElementById({json.dumps(f'confirm-{name}')}) === null",
        f"the {name} dialog to close",
        seconds=30,
    )


# One task from Ready to Done, with its drawer open the whole way.

TITLE = "SHIP the board's empty state"
COMMAND = "pytest tests/board -q"
# The command the fake agent asks leave for, unless a test makes it ask another (fake_acp.ASK_TOOL).
ASKED = ASK_TOOL["rawInput"]["command"]
QUESTION = "Which branch should the pull request go against, main or release?"
REPLY = "PUBLISH it against main"
PULL = {
    "number": 41,
    "state": "OPEN",
    "isDraft": False,
    "title": "The board's empty state",
    "url": "https://github.com/north/app/pull/41",
}


# The points the agent's turns wait at, in order: the test opens each one once.
STEPS = ("runs a command", "asks a permission", "asks a question", "opens a pull request")


def _waits(fake, process, gate: threading.Event) -> bool:
    """Hold a turn script until the test sets `gate`, and answer whether to go on: False once the
    turn was cancelled or its process ended, which is how a turn left waiting ends with its test."""
    since = len(fake.seen)
    while not gate.wait(0.01):
        if process.ended.is_set() or "session/cancel" in [method for method, _ in fake.seen[since:]]:
            return False
    return True


def _works(gates: dict):
    """The agent's first turn, on its brief: it runs a command, asks leave to delete the build
    folder, and once answered ends the turn with a question. The test opens each step."""

    def turn(fake, process) -> str:
        if not _waits(fake, process, gates["runs a command"]):
            return "cancelled"
        call = {"toolCallId": "c1", "kind": "execute", "title": COMMAND}
        fake.update(process, {"sessionUpdate": "tool_call", "status": "in_progress", **call})
        if not _waits(fake, process, gates["asks a permission"]):
            return "cancelled"
        asked = fake._request(process)
        while fake.answer_to(asked) is None:
            if process.ended.is_set():
                return "cancelled"
            time.sleep(0.01)
        if not _waits(fake, process, gates["asks a question"]):
            return "cancelled"
        fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed"})
        fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": QUESTION}})
        return "end_turn"

    return turn


def _publishes(gates: dict, host, bead: str):
    """The agent's turn on the reply: it works until the test lets it open its pull request, which
    the seed's host then lists on the task's branch as GitHub would, and ends the turn."""

    def turn(fake, process) -> str:
        said = {"type": "text", "text": "Opening the pull request against main."}
        fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": said})
        if not _waits(fake, process, gates["opens a pull request"]):
            return "cancelled"
        host.origin.add(f"task/{bead}")
        host.pulls.append(PULL | {"headRefName": f"task/{bead}"})
        call = {"toolCallId": "c2", "kind": "execute", "title": "gh pr create --base main"}
        fake.update(process, {"sessionUpdate": "tool_call", "status": "completed", **call})
        return "end_turn"

    return turn


def _lands(life, column: str, state: str) -> None:
    """Wait for the journey's task, alone on its board, to show `state` in `column`: its card
    there, and that column's count at 1 with every other at 0."""
    _moves(life.page, life.short, column, state)
    alone = {each: int(each == column) for each in COLUMNS}
    until(
        life.page,
        f"""((counts, expected) =>
            Object.keys(counts).length === Object.keys(expected).length
            && Object.entries(expected).every(([key, count]) => counts[key] === count)
        )({COLUMN_COUNTS}, {json.dumps(alone)})""",
        f"the counts to show one task, in {column}",
        seconds=30,
    )


def _starts(life) -> None:
    page, drawer = life.page, life.drawer
    _lands(life, "todo", "ready")
    assert _chip(page, drawer) == "Ready"
    assert _offers(page, drawer) == ["Start", "Cancel"] and _filled(page, drawer) == ["Start"]

    page("click", f"#{drawer}-action-start")
    wait_for(lambda: life.posts.made("/act"), "the press to reach the server")
    life.seed.until("the agent is starting", lambda: life.status() == "starting")
    # Its agent is slow to open a session: the board's next look shows the task Starting.
    _watched(life.repo)
    until(page, f"{_chip_expr(drawer)} === 'Starting'", "the chip to read Starting", seconds=30)
    _lands(life, "working", "starting")
    life.session.set()
    until(page, f"{_chip_expr(drawer)} === 'Working'", "the chip to read Working", seconds=30)
    _lands(life, "working", "working")
    until(
        page,
        f"['Reply', 'Stop'].every((word) => {_offers_expr(drawer)}.includes(word))",
        "the bar to offer Reply and Stop",
        seconds=30,
    )
    assert [(body["verb"], body["harness"]) for body in life.posts.made("/act")] == [("start", "codex")]
    assert life.repo.tracker.bd.beads[life.bead]["status"] == "in_progress"
    assert life.fake.prompts()[0].startswith(f"Task {life.bead}: {TITLE}")


def _shows_its_tool_call(life) -> None:
    page = life.page
    life.gates["runs a command"].set()
    _hover(page, life.short)
    until(
        page,
        f"({_summary_contents(life.short)})?.line === 'Running a command'",
        "the summary's line",
        seconds=30,
    )
    _leave(page, life.short)
    _in_feed(page, life.drawer, "tool", f"execute · {COMMAND} · in progress")
    assert len(_lines(page, life.drawer, "tool")) == 1


def _asks_a_permission(life) -> None:
    page, drawer = life.page, life.drawer
    assert _badge(page) == "" and _js(page, "document.title") == "Board"
    assert not _in_page(page, f"{drawer}-action-allow")

    life.gates["asks a permission"].set()
    _lands(life, "needs_you", "needs_you")
    until(page, f"{_badge_expr()} === '1'", "the header's count to read 1", seconds=30)
    assert _js(page, "document.title") == "(1) Board"
    until(
        page,
        f"document.getElementById({json.dumps(drawer + '-action-allow')}) !== null",
        "the permission card in the open drawer",
        seconds=30,
    )
    assert _in_view(page, f"{drawer}-permission-shown") and _in_view(page, f"{drawer}-action-allow")
    assert ASKED in _text(page, f"{drawer}-permission-shown")
    assert [words for words, _ in _buttons(page, f"#{drawer}-permission")] == ["Allow once", "Deny"]
    until(page, "(window.__notifications ?? []).length > 0", "the notification", seconds=30)
    assert _notified(page) == [{"tag": life.uid, "closed": False}]


def _is_allowed_once(life) -> None:
    page, drawer = life.page, life.drawer
    [asked] = life.fake.asked
    armed(page, f"{drawer}-action-allow")
    page("click", f"#{drawer}-action-allow")
    _lands(life, "working", "working")
    until(
        page,
        f"document.getElementById({json.dumps(drawer + '-permission-shown')}) === null",
        "the permission card to go",
        seconds=30,
    )
    assert not _in_page(page, f"{drawer}-action-allow") and not _in_page(page, f"{drawer}-action-deny")
    until(page, f"{_badge_expr()} === ''", "the header's count to go", seconds=30)
    assert _js(page, "document.title") == "Board"
    _in_feed(page, drawer, "permission", "allowed")
    assert life.fake.answer_to(asked) == ALLOWED
    assert life.posts.verbs() == ["start", "allow"]
    assert life.posts.made("/act")[1]["request"] == str(asked)
    # The one notification, now closed: the card's two reasons to alert made no second.
    assert _notified(page) == [{"tag": life.uid, "closed": True}]


def _asks_a_question(life) -> None:
    page = life.page
    life.gates["asks a question"].set()
    _lands(life, "needs_you", "needs_you")
    shown = _hover(page, life.short)
    assert (shown["verb"], shown["words"]) == ("reply", "Reply")
    _leave(page, life.short)
    _in_feed(page, life.drawer, "agent", QUESTION)
    assert _badge(page) == "1"


def _is_answered(life) -> None:
    page, drawer = life.page, life.drawer
    area = f"#{drawer}-reply .reply-text"
    page("click", area)
    page("keyboard", "type", REPLY)
    assert page("get", "value", area)["value"] == REPLY
    page("click", f"#{drawer}-reply .reply-send")
    _lands(life, "working", "working")
    _in_feed(page, drawer, "you", REPLY)
    assert page("get", "value", area)["value"] == ""
    assert [body["text"] for body in life.posts.made("/reply")] == [REPLY]
    wait_for(lambda: f"comment: {REPLY}" in life.fake.prompts()[-1], "the agent to hear the reply")


def _opens_a_pull_request(life) -> None:
    page, drawer = life.page, life.drawer
    assert "Merge" not in _offers(page, drawer)
    life.gates["opens a pull request"].set()
    _lands(life, "in_review", "in_review")
    link = f"document.querySelector('#{drawer}-fields a')"
    until(
        page,
        f"{link}?.href === {json.dumps(PULL['url'])}",
        "the drawer to link the pull request",
        seconds=30,
    )
    assert _js(page, f"{link}.textContent") == f"#{PULL['number']}"
    assert _chip(page, drawer) == "In review"
    assert _offers(page, drawer)[0] == "Merge" and _filled(page, drawer) == ["Merge"]


def _is_merged(life) -> None:
    page, drawer, seed = life.page, life.drawer, life.seed
    assert _counts(page)["done"] == 0
    _js(page, WINDOWS)
    # The bar stands above the feed, which the journey's steps left the drawer scrolled past: the user
    # scrolls back to the top of the drawer before pressing Merge.
    _js(page, f"document.getElementById({json.dumps(drawer)}).closest('.board-drawer').scrollTop = 0; 1")
    page("click", f"#{drawer}-action-merge")
    armed(page, "confirm-merge-go")
    # The dialog alone merges nothing: its Confirm and the passkey are still to come.
    assert life.posts.made("/merge") == [] and _merges(seed) == []
    page("click", "#confirm-merge-go")
    _use_passkey(page)
    _close_dialog(page, "merge", f"Merged pull request #{PULL['number']}")
    _unfold_done(life.page)
    _lands(life, "done", "done")
    assert _chip(page, drawer) == "Done" and _buttons(page, f"#{drawer}-actions") == []
    assert _merges(seed) == [["gh", "pr", "merge", str(PULL["number"]), "--merge", "--match-head-commit", HEAD]]
    assert life.repo.tracker.bd.beads[life.bead]["status"] == "closed"


def _never_reloaded(life) -> None:
    page = life.page
    shown = read(
        page,
        page_mark="window.avStayed ?? null",
        drawer_mark="document.querySelector('.drawer')?.avKept ?? ''",
        drawer_open=f"document.getElementById({json.dumps(life.drawer)}) !== null",
        recorded_toasts="window.avToasts ?? null",
    )
    assert shown["page_mark"] == "yes", "the page was loaded again"
    assert shown["drawer_mark"] == "marked", "the drawer closed on the way"
    assert shown["drawer_open"]
    assert shown["recorded_toasts"] == [] and _toasts(page) == []
    # One post for each press that changes something, and the reads the dialog and the bar make.
    made = life.posts.routes()
    assert made.pop("/start-plan") >= 1
    assert made == {"/act": 2, "/reply": 1, "/pull": 1, "/register": 1, "/merge": 1}
    assert life.posts.verbs() == ["start", "allow"]


def test_a_task_goes_from_start_to_merged(board_at, seeded, posts, page, monkeypatch, subtests):
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    _owner()
    _gh_shows(seed, monkeypatch)
    gates, session = {name: threading.Event() for name in STEPS}, threading.Event()
    bead = repo.tracker.bd.create(TITLE, description="Say what the board is for while it holds no task.")
    turns = {"SHIP": _works(gates), "PUBLISH": _publishes(gates, seed.host, bead)}
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", hold_new=session, turns=turns)
    live.refresh(repo.project)
    view = _view(bead)
    page = _board(board_at, unfold=False)
    page("eval", NOTIFICATIONS)
    drawer = _open(page, view["short"])
    _js(page, MARKS)
    life = SimpleNamespace(
        page=page,
        seed=seed,
        repo=repo,
        bead=bead,
        fake=fake,
        gates=gates,
        session=session,
        posts=posts,
        uid=view["uid"],
        short=view["short"],
        drawer=drawer,
        status=lambda: supervisor.held(repo.project).get(bead, {}).get("status"),
    )
    steps = {
        "starts": _starts,
        "shows its tool call": _shows_its_tool_call,
        "asks a permission": _asks_a_permission,
        "is allowed once": _is_allowed_once,
        "asks a question": _asks_a_question,
        "is answered": _is_answered,
        "opens a pull request": _opens_a_pull_request,
        "is merged": _is_merged,
        "never reloaded": _never_reloaded,
    }
    for name, run_one in steps.items():
        with subtests.test(name):
            run_one(life)


# The other moves a user makes.

# A word of what a resumed agent is told (act's RESUME_TEXT): the fake holds that turn as it holds its first.
RESUMED = "Continue"


def test_stop_then_resume(board_at, seeded, posts):
    seed = seeded()
    assert RESUMED in lifecycle.RESUME_TEXT.split()
    bead, fake = _scripted(seed, "HOLD the release notes open", turns={"HOLD": _holds, RESUMED: _holds})
    _started(seed, bead, "working")
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    _js(page, MARKS)
    assert _card(page, short) == ("working", "working")
    waiting = _counts(page)["needs_you"]

    stop_now(page, drawer)  # Stop is guarded behind its confirm, like Cancel
    _moves(page, short, "needs_you", "stopped")
    wait_for(lambda: _chip(page, drawer) == "Stopped", "the chip to read Stopped")
    assert _counts(page)["needs_you"] == waiting + 1 and _offers(page, drawer)[0] == "Resume" and _filled(page, drawer) == ["Resume"]
    close_dialog(page, "stop")  # the answered dialog stays until closed, as Cancel's does
    shown = _hover(page, short)
    assert (shown["label"], shown["verb"], shown["words"]) == ("Stopped", "resume", "Resume")
    assert posts.verbs() == ["stop"] and not supervisor.holds(f"sess-{bead}")

    page("click", f"#card-{short}-action-resume")
    _moves(page, short, "working", "working")
    _leave(page, short)
    wait_for(lambda: _chip(page, drawer) == "Working", "the chip to read Working")
    assert _counts(page)["needs_you"] == waiting
    assert "Stop" in _offers(page, drawer) and "Resume" not in _offers(page, drawer)
    assert posts.verbs() == ["stop", "resume"] and posts.routes() == {"/act": 2}
    assert len(fake.spawned) == 2 and fake.prompts()[-1] == lifecycle.RESUME_TEXT
    assert _js(page, "[window.avStayed, window.avToasts]") == ["yes", []]


def test_a_failed_start_then_try_again(board_at, seeded, posts):
    _owner(); seed = seeded()  # one line: the file is at its length ratchet
    # Its agent asks for a sign-in before it opens a session: a start that fails, with that cause.
    bead, fake = _scripted(seed, "HOLD the docs build", needs_login=True, turns={"HOLD": _holds})
    live.refresh(seed.repos[0].project)
    cause = "Sign in to codex in a terminal, then press Try again."
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    assert _card(page, short) == ("todo", "ready")

    page("click", f"#{drawer}-action-start")
    _moves(page, short, "needs_you", "failed")
    wait_for(lambda: _chip(page, drawer) == f"Failed: {cause}", "the chip to give the cause")
    shown = _hover(page, short)
    _leave(page, short)
    assert (shown["line"], shown["verb"], shown["words"]) == (cause, "try_again", "Try again")
    assert _offers(page, drawer)[0] == "Try again" and _filled(page, drawer) == ["Try again"]
    # The press that started nothing says so once, in the server's words, until it is closed.
    [said] = wait_for(lambda: _toasts(page), "the refused start to say why")
    assert said.startswith(f"codex did not start: {cause}")
    page("click", "#toasts .toast-close")
    wait_for(lambda: not _toasts(page), "the closed toast to go")

    fake.needs_login = False  # the owner signed in, in a terminal
    page("click", f"#{drawer}-action-try_again")
    _moves(page, short, "working", "working")
    wait_for(lambda: _chip(page, drawer) == "Working", "the chip to read Working")
    made = posts.routes()
    assert posts.verbs() == ["start", "try_again"] and made.pop("/start-plan") >= 1 and made == {"/act": 2}
    assert len(fake.spawned) == 2 and fake.prompts() == [fake.prompts()[0]]
    assert fake.prompts()[0].startswith(f"Task {bead}: HOLD the docs build")
    assert _toasts(page) == []


def test_cancel_then_reopen(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    bead = repo.tracker.bd.create("Trim the release notes")
    assert step(repo.project, "start", bead).done
    assert step(repo.project, "stop", bead).done
    wait_for(lambda: _view(bead)["state"] == "stopped", "the board to show the task Stopped")
    short = _view(bead)["short"]
    page = _board(board_at, unfold=False)
    drawer = _open(page, short)
    _js(page, MARKS)
    assert _card(page, short) == ("needs_you", "stopped")

    page("click", f"#{drawer}-action-cancel")
    armed(page, "confirm-cancel-go")
    # The dialog alone cancels nothing: its Confirm is still to come.
    assert posts.verbs() == [] and _card(page, short) == ("needs_you", "stopped")
    page("click", "#confirm-cancel-go")
    _close_dialog(page, "cancel", f"{bead} was cancelled.")
    _unfold_done(page)
    _moves(page, short, "done", "cancelled")
    assert _chip(page, drawer) == "Cancelled"
    assert _offers(page, drawer) == ["Reopen"] and _filled(page, drawer) == ["Reopen"]
    assert repo.tracker.bd.beads[bead]["close_reason"] == board_state.CANCEL_REASON

    page("click", f"#{drawer}-action-reopen")
    _moves(page, short, "needs_you", "stopped")
    wait_for(lambda: _chip(page, drawer) == "Stopped", "the chip to read Stopped")
    assert _offers(page, drawer)[0] == "Resume"
    assert posts.verbs() == ["cancel", "reopen"] and posts.routes() == {"/cancel-plan": 1, "/act": 2}
    assert repo.tracker.bd.beads[bead]["status"] != "closed"
    assert _js(page, "[window.avStayed, window.avToasts]") == ["yes", []]


def test_a_merged_prerequisite_frees_its_dependent(board_at, seeded, posts, monkeypatch):
    seed = seeded()
    south = seed.repos[1]
    _owner()
    _gh_shows(seed, monkeypatch)
    review = seed.task("in_review")
    waiting = south.tracker.bd.create("Announce the seeded board's page")
    south.tracker.bd.block(waiting, review)
    live.refresh(south.project)
    needed, dependent = _view(review), _view(waiting)
    assert dependent["needs"] == [needed["uid"]]
    page = _board(board_at)
    card = f"card-{dependent['short']}"
    shown = _hover(page, dependent["short"])
    _leave(page, dependent["short"])
    assert _waits_on(shown["label"], needed) and shown["verb"] == ""
    assert _card(page, dependent["short"]) == ("todo", "waiting")
    drawer = _open(page, needed["short"])
    _js(page, "window.avStayed = 'yes'")

    _merge(page, drawer)
    wait_for(lambda: (_attr(page, card, "aria-label") or "").endswith("— Ready"), "the dependent to turn Ready")
    _close_dialog(page, "merge", f"Merged pull request #{needed['pr']['number']}")
    shown = _hover(page, dependent["short"])
    assert (shown["label"], shown["verb"], shown["words"]) == ("Ready", "start", "Start")
    assert _card(page, dependent["short"]) == ("todo", "ready")
    assert _js(page, "window.avStayed") == "yes"
    assert len(_merges(seed)) == 1
    made = posts.routes()
    assert made.pop("/start-plan") >= 1 and made == {"/pull": 1, "/register": 1, "/merge": 1}
    assert south.tracker.bd.beads[review]["status"] == "closed"


def _progress(page, lane: str) -> dict:
    """A lane's progress bar as it is drawn: its title, its value, and the width of its fill as
    styled and as drawn, in pixels."""
    return _js(
        page,
        f"""(() => {{
          const bar = document.getElementById({json.dumps(lane + "-progress")});
          const fill = bar.querySelector("i");
          return {{ title: bar.title, value: bar.getAttribute("aria-valuenow"), styled: fill.style.width,
                   drawn: fill.getBoundingClientRect().width }};
        }})()""",
    )


def test_epic_progress_moves_as_a_child_finishes(board_at, seeded):
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    bd = repo.tracker.bd
    epic = bd.create("Ship the first release", kind="epic")
    children = [bd.create(f"Release step {n}", parent=epic) for n in range(1, 6)]
    for child in children[:3]:
        assert bd.run(["bd", "close", child, "--reason", "landed on main"]) == 0
    live.refresh(repo.project)
    lane = f"lane-{_view(epic)['short']}"
    page, _ = board_at("group=epic")
    wait_for(lambda: "3/5 done" in _text(page, f"{lane}-head"), "the lane's head to read 3 of 5")
    _js(page, "window.avStayed = 'yes'")
    before = _progress(page, lane)
    assert (before["title"], before["value"], before["styled"]) == ("3 of 5 done", "60", "60%")

    # One more child lands, as its merge leaves the tracker, and the board's watch sees it.
    assert bd.run(["bd", "close", children[3], "--reason", "landed on main"]) == 0
    _watched(repo)
    wait_for(lambda: "4/5 done" in _text(page, f"{lane}-head"), "the lane's head to read 4 of 5")
    after = _progress(page, lane)
    assert (after["title"], after["value"], after["styled"]) == ("4 of 5 done", "80", "80%")
    wait_for(lambda: _progress(page, lane)["drawn"] > before["drawn"] > 0, "the bar to be wider")
    assert _js(page, "window.avStayed") == "yes"
