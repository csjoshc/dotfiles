"""The permission card in a real Chrome driven by agent-browser: answering an agent's request
once or for the turn, what the card shows, and a dropped press told apart from a refused one.
The seeded board and the page come from this directory's conftest."""


import json
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from avlib import acp, act, views
from avlib.routes import board_stream, shell
from board_ui_support import (
    asking as _asking,
)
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
    second_request as _second_request,
)
from board_ui_support import (
    text_of as _text,
)
from board_ui_support import (
    view_of as _view,
)
from board_waits import armed, settled
from browser_support import wait_for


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


def _shown(page, drawer: str) -> str:
    return _text(page, f"{drawer}-permission-shown")


def _unfenced(shown: str) -> str:
    """What the server's `shown` holds between its two fence lines: the request itself."""
    first, *lines, last = shown.split("\n")
    assert first == last and len(first) >= 3 and set(first) == {"`"}, shown
    return "\n".join(lines)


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


ALLOWED = {"outcome": {"outcome": "selected", "optionId": "yes"}}


DENIED = {"outcome": {"outcome": "selected", "optionId": "no"}}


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
