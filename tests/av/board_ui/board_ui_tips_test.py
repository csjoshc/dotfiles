"""Action tips and keyboard order in a real Chrome driven by agent-browser: Tab walks the actions
and leaves them, a tip never takes another button's press and lies inside the window, and every
text keeps its contrast. The seeded board and the page come from this directory's conftest."""


import json
import threading
from types import SimpleNamespace

import pytest
from avlib.act import hooks
from avlib.act.landing import step
from avlib.routes import board_stream, shell
from board_ui_support import (
    asking as _asking,
)
from board_ui_support import (
    busy as _busy,
)
from board_ui_support import (
    canvas_contrasts,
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
    toasts as _toasts,
)
from board_ui_support import (
    view_of as _view,
)
from board_waits import settled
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
                # A tour holds every answer while it presses each verb in turn, longer than 30s on a loaded host.
                gate.wait(120)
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
    if verb in ("cancel", "stop"):
        return int(_js(page, f"window.__board.getState().dialog?.name === '{verb}'"))
    if verb == "reply":
        return int(_js(page, "window.__board.getState().drawer?.part === 'reply'"))
    if verb == "diff":
        return len(posts.made("/diff"))
    return len([body for body in posts.made("/act") if body["verb"] == verb])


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


def test_tab_walks_the_actions_and_leaves_them(board_at, seeded):
    seed = seeded()
    asking = _asking(seed)
    for bead, expected in (
        (seed.task("ready"), ["action-start", "harness", "action-cancel"]),
        (
            asking,
            [
                "action-diff",
                "action-open",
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


@pytest.mark.parametrize("width", [375, 1280])
def test_a_tip_never_takes_another_buttons_press(board_at, seeded, posts, width):
    """The pointer rests on each button of the bar until its tip shows, then moves to the next
    button and presses. No tip lies over another button of the bar or takes a pointer event, a tip
    is gone once the pointer left its own button, and the press runs the next button's action once."""
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    page("set", "viewport", str(width), "800")
    verbs = [action["verb"] for action in view["actions"]]
    assert verbs == ["reply", "diff", "open", "terminal", "stop", "cancel"]
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")
    # Each press's answer is held, so the bar keeps its buttons while the pointer goes round it.
    posts.hold("/act")
    posts.hold("/diff")
    centre = "(() => {{ const at = document.getElementById('{0}').getBoundingClientRect();"
    centre += " return [Math.round(at.left + at.width / 2), Math.round(at.top + at.height / 2)]; }})()"
    _js(page, EVERY_FRAME)
    # Cancel's and Stop's dialogs cover the bar, so both are pressed last, with the first one's
    # dialog closed before the second is pressed: the round starts with the pointer on Stop.
    presses = [verb for verb in verbs if verb not in ("cancel", "stop")] + ["cancel", "stop"]
    ran = dict.fromkeys(verbs, 0)  # a dialog verb's count falls back to 0 once its dialog closes
    for rested, pressed in zip([presses[-1], *presses[:-1]], presses, strict=True):
        resting, pressing = f"{drawer}-action-{rested}", f"{drawer}-action-{pressed}"
        # A Reply scrolled the drawer to its box, and the pointer lies where it last pressed: the
        # bar is brought back, and the pointer comes to the button from outside it.
        _js(page, f"document.getElementById('{drawer}-actions').scrollIntoView()")
        if width == 1280:
            # The bar brought into view lands clear of the sticky head, not under it.
            clear = _js(
                page,
                f"document.getElementById('{pressing}').getBoundingClientRect().top"
                f" - document.getElementById('{drawer}-head').getBoundingClientRect().bottom",
            )
            assert clear >= 0, (width, rested, pressed, clear)
        page("mouse", "move", "1", "1")
        page("hover", f"#{resting}")
        # A held answer that timed out on the page takes its running label back, and the bar re-wraps
        # under a pointer that has not moved: put the pointer on the button where it now lies.
        rx, ry = _js(page, centre.format(resting))
        page("mouse", "move", str(rx), str(ry))
        try:
            box = _resting_box(page, f"{resting}-tip")
        except AssertionError:
            # The last running label timed out during the wait and the bar re-wrapped under the
            # pointer, closing the tip: centre the pointer again, where the button now lies.
            rx, ry = _js(page, centre.format(resting))
            page("mouse", "move", str(rx), str(ry))
            box = _resting_box(page, f"{resting}-tip")
        where = (width, rested, pressed, box)
        assert _covered(page, resting, box) == [], where
        assert box["takes"] == "none", where

        # The pointer goes to the next button in steps, as a hand moves it, and presses there.
        (x0, y0), (x1, y1) = (_js(page, centre.format(button)) for button in (resting, pressing))
        for n in range(1, 5):
            page("mouse", "move", str(x0 + (x1 - x0) * n // 4), str(y0 + (y1 - y0) * n // 4))
        wait_for(
            lambda resting=resting: not _in_page(page, f"{resting}-tip"), f"the tip of {rested} to close", seconds=5
        )
        # Where the press lands is read again now, for the same re-wrap: the steps above aimed at
        # where the button lay when they started.
        x1, y1 = _js(page, centre.format(pressing))
        page("mouse", "move", str(x1), str(y1))
        under = f"document.getElementById('{pressing}').contains(document.elementFromPoint({x1}, {y1}))"
        assert _js(page, under), where
        after = {**{verb: max(_ran(page, posts, verb), ran[verb]) for verb in verbs}, pressed: 1}
        page("mouse", "down")
        page("mouse", "up")
        wait_for(lambda pressed=pressed: _ran(page, posts, pressed), f"the press on {pressed} to run it")
        settled(page)
        assert {verb: max(_ran(page, posts, verb), ran[verb]) for verb in verbs} == after, where
        ran[pressed] = 1
        if pressed in ("cancel", "stop") and pressed != presses[-1]:
            # Its dialog covers the bar: close it (running nothing) before the next press.
            page("click", f"#confirm-{pressed}-keep")
            wait_for(lambda pressed=pressed: not _in_page(page, f"confirm-{pressed}"), f"the {pressed} dialog to close")
    assert ran == dict.fromkeys(verbs, 1)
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
    assert step(seed.repos[0].project, "deny", bead, request=str(first)).done
    wait_for(lambda: _in_page(page, f"{drawer}-permission-changed"), "the card to say the request changed")
    view = _view(bead)
    view["request"]["note"] = "Read the updated request before answering."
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
        found = canvas_contrasts(page, TEXTS, visible_only=True, by_class=True)
        kinds = {kind for name, _ in found for kind in name.split(":")[0].split()}
        shown = {"action-tip", "toast-said", "permission-note", "permission-changed", "action-busy"}
        assert len(found) >= 17 and shown <= kinds, found
        low += [f"{theme} {name} {ratio:.2f}" for name, ratio in found if ratio < 4.5]
        page("mouse", "move", "1", "1")
        wait_for(lambda: not _in_page(page, f"{drawer}-action-start-tip"), "the tip to close")
    assert low == [], low
