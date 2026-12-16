"""The permission card in a real Chrome driven by agent-browser: answering an agent's request
once or for the turn, what the card shows, and a dropped press told apart from a refused one.
The seeded board and the page come from this directory's conftest."""


import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from avlib import threads
from avlib.acp import client
from avlib.act import hooks
from avlib.act.landing import step
from avlib.board import paths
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
    refresh_repo as _refresh_repo,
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


def _shown(page, drawer: str) -> str:
    return _text(page, f"{drawer}-permission-shown")


def _unfenced(shown: str) -> str:
    """What the server's `shown` holds between its two fence lines: the request itself."""
    first, *lines, last = shown.split("\n")
    assert first == last and len(first) >= 3 and set(first) == {"`"}, shown
    return "\n".join(lines)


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


def test_a_long_command_scrolls_without_widening_the_drawer(board_at, seeded):
    seed = seeded()
    lines = [f"step-{n:02d} " + "x" * 42 for n in range(40)]
    command = "\n".join(lines)
    assert len(command) == 2039
    tool = {"toolCallId": "t9", "title": "Run the long script", "kind": "execute", "rawInput": {"command": command}}
    bead = _asking(seed, tool=tool)
    page, _, drawer = _open(board_at, bead, "permission")
    block = f"{drawer}-permission-shown"
    wait_for(lambda: _in_page(page, block), "the permission card")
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
        "the second request is open", lambda: second in client._TASKS[(client.project_key(repo.project), bead)].requests
    )
    assert step(repo.project, "deny", bead, request=str(first)).done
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
    assert step(repo.project, "deny", bead, request=str(first)).done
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


def _reload(page):
    """Open the board's address again as a new visit: a full load, never a fragment edit."""
    url = page("get", "url")["url"]
    page("open", "about:blank")
    page("open", url)
    wait_for(lambda: _js(page, "!!window.__board"), "the board to load again")


def test_reply_draft_survives_reload(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    area = f"#{drawer}-reply .reply-text"
    wait_for(lambda: _in_page(page, drawer + "-reply"), "the reply box")
    page("fill", area, "half a thought")

    _reload(page)
    wait_for(lambda: _in_page(page, drawer + "-reply"), "the drawer to open again")
    wait_for(lambda: page("get", "value", area)["value"] == "half a thought", "the draft to come back")

    # The draft is the task's own: the task stepped to opens with an empty box.
    other = _view(seed.task("stopped"))
    _dispatch(page, {"type": "openDrawer", "uid": other["uid"]})
    other_root = f"drawer-{other['short']}"
    wait_for(lambda: _in_page(page, f"{other_root}-reply"), "the other task's reply box")
    settled(page)  # its kept draft is read after the box draws, not before
    assert page("get", "value", f"#{other_root}-reply .reply-text")["value"] == ""


def test_reply_footer_stays_at_the_bottom_while_the_drawer_scrolls(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    footer = f"{drawer}-reply"
    wait_for(lambda: _in_page(page, footer), "the reply footer")
    assert _js(page, f"document.getElementById('{footer}').closest('.drawer-scroll') === null")

    page("set", "viewport", "1200", "320")
    wait_for(
        lambda: _js(page, "(() => { const el = document.querySelector('.drawer-scroll');"
                    " return el.scrollHeight > el.clientHeight; })()"),
        "the drawer's parts to scroll",
    )
    assert _js(
        page,
        "(() => { const el = document.querySelector('.drawer-scroll');"
        " el.scrollTop = Math.min(200, el.scrollHeight - el.clientHeight); return el.scrollTop; })()",
    ) > 0

    top, bottom, drawer_top, drawer_bottom = _js(
        page,
        f"(() => {{ const f = document.getElementById('{footer}').getBoundingClientRect();"
        " const d = document.querySelector('.board-drawer').getBoundingClientRect();"
        " return [f.top, f.bottom, d.top, d.bottom]; })()",
    )
    assert drawer_top <= top, "the footer is above the drawer's own top"
    assert drawer_bottom - 1 <= bottom <= drawer_bottom + 1, "the footer left the drawer's bottom"


def test_held_task_channel_and_reply(board_at, seeded):
    """A handed task's drawer names the channel its replies travel by and how many of its requests are
    held on it, and a task whose agent offers neither Allow nor Deny still offers Reply."""
    seed = seeded()
    repo = seed.repos[1]
    bead = seed.task("stopped", 1)
    repo.tracker.bd.beads[bead]["metadata"].update(
        {"av_terminal": "copied", "av_handoff_at": datetime.now(UTC).isoformat()}
    )
    thread = threads.Thread(paths.task_subject(repo.project, bead))
    thread.add_request("chat", "held one")
    thread.add_request("chat", "held two")
    _refresh_repo(repo)
    page, view, drawer = _open(board_at, bead)
    assert view["handoff"]["held"] == 2 and "codex queue" in view["handoff"]["channel"]
    wait_for(lambda: "2 held" in _text(page, f"{drawer}-handoff"), "the held count to show")
    assert "codex queue" in _text(page, f"{drawer}-handoff")

    # An agent that offers only an always-allow leaves no actionable answer on the card, so the
    # drawer offers Reply instead of a reply box that only says there is none.
    asked = _asking(seed, options=[{"optionId": "always", "name": "Always allow", "kind": "allow_always"}])
    answered = _view(asked)
    assert answered["request"]["allow"] == "" and answered["request"]["deny"] == ""
    assert "reply" in [action["verb"] for action in answered["actions"]]
    other = f"drawer-{answered['short']}"
    _dispatch(page, {"type": "openDrawer", "uid": answered["uid"], "part": "permission"})
    wait_for(lambda: _in_page(page, f"{other}-permission-shown"), "the permission card")
    assert not _in_page(page, f"{other}-action-allow") and not _in_page(page, f"{other}-action-deny")
    wait_for(lambda: _in_page(page, f"{other}-reply"), "the reply footer")
    assert _js(page, f"document.querySelector('#{other}-reply .reply-text')?.readOnly") is False

