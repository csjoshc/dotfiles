"""The Cancel and Merge dialogs in a real Chrome driven by agent-browser: each lists what the server
says it will do, nothing runs before its one Confirm, and a merge waits for the owner's passkey,
answered here with the recorded WebAuthn fixtures and merged by the seed's gh in memory.
A dialog is opened through the drawer's own action button, a frame id.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import http.client
import json
import threading
from types import SimpleNamespace

import pytest
from avlib import act, board, core, passkey, pulls, views
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_waits import armed, outlast, settled
from browser_support import make_fixtures, wait_for

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# The passkey window, kept from opening: each one the page asks for is recorded with its address,
# and is open until the test closes it.
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


@pytest.fixture()
def posts():
    """What the page posts to the routes a dialog uses: `made(route)` is each body in order.
    `hold(route)` keeps that route's answers back until `release()`, and `refuse(route, said)` has
    the route refuse in those words until `allow(route)`."""
    seen: list[tuple[str, dict]] = []
    held: set[str] = set()
    refused: dict[str, str] = {}
    gate = threading.Event()
    routes = {route: shell._POSTS[route] for route in ("/act", "/merge", "/cancel-plan", "/pull", "/register")}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            if route in held:
                gate.wait(30)
            if route in refused:
                raise core.Refused(refused[route])
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route],
            hold=held.add,
            release=gate.set,
            refuse=refused.__setitem__,
            allow=refused.pop,
        )
    finally:
        gate.set()
        shell._POSTS.update(routes)


@pytest.fixture()
def gh(seeded, monkeypatch):
    """gh's view of one pull request, answered from the seed's host in memory: open and mergeable at
    HEAD, with markup in its title. `gh["mergeable"]` is gh's word for it, which a test changes."""
    seed = seeded()
    said = {"mergeable": "MERGEABLE"}

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        shown = pull | {"title": "Draw <b>the</b> page", "baseRefName": "main", "headRefOid": HEAD}
        return json.dumps(shown | said)

    monkeypatch.setattr(pulls, "_view", view)
    return said


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def _focused(page) -> str:
    """Where the focus rests two frames on: the library hands it on from the guards at a dialog's ends."""
    return _js(
        page,
        "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() =>"
        " done(document.activeElement?.id || document.activeElement?.tagName || 'none'))))",
    )


def _state(page, uid: str):
    """The state the page's store holds for the task `uid`."""
    return _js(
        page,
        f"window.__board.getState().tasks.find((each) => each.uid === {json.dumps(uid)})?.state ?? null",
    )


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _dialog(board_at, bead: str, verb: str):
    """Open `bead`'s drawer through the address and press its Cancel or Merge: the page, the task's
    view and the id of the button that opened the dialog, once the dialog is drawn."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    button = f"drawer-{view['short']}-action-{verb}"
    wait_for(lambda: _in_page(page, button), f"{button} to show")
    # A dialog an earlier step of the test left open goes first: the address alone closes none.
    _js(page, "window.__board.dispatch({ type: 'closeDialog' }); 1")
    wait_for(lambda: not _js(page, "document.querySelector('[role=dialog]') !== null"), "no dialog to be open")
    _js(page, WINDOWS)
    page("click", f"#{button}")
    wait_for(lambda: _in_page(page, f"confirm-{verb}"), f"the {verb} dialog")
    return page, view, button


def _dirty(seed) -> tuple[str, str]:
    """The seed's Working task with a file not committed in its worktree: the bead and the worktree."""
    bead = seed.task("working")
    worktree = seed.repos[0].tracker.bd.beads[bead]["metadata"]["av_worktree"]
    seed.host.dirty[worktree] = ["notes.txt"]
    return bead, worktree


def _owner() -> None:
    """Register the owner's passkey, the fixtures' test key, as the `gh` fixture of tests/av does."""
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def _windows(page) -> list[dict]:
    """Each passkey window the page asked for: its address, and whether it is closed."""
    return _js(page, "window.opened.map((win) => ({ address: win.address, closed: win.closed }))")


def _use_passkey(page, registers: bool = False) -> None:
    """Answer the challenge of the passkey window the dialog opened last as that window posts it —
    under localhost on the shell port, from its own origin — with the owner's assertion, or with a
    new passkey for a registration. The window then closes, as the real one does."""
    address = wait_for(lambda: (_windows(page) or [{}])[-1].get("address"), "the dialog to open the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    assert len(ticket) == 43, address
    made = make_fixtures.registration if registers else make_fixtures.assertion
    answer = made(ticket, origin=f"http://{host}")
    body = json.dumps({"assertion": None, "credential": answer} if registers else answer).encode()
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


def _merges(seed) -> list[list[str]]:
    """The merge calls that reached the seed's gh."""
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


# Cancel.


def test_cancel_lists_its_effects_before_confirm(board_at, seeded, posts):
    seed = seeded()
    bead, worktree = _dirty(seed)
    page, view, opener = _dialog(board_at, bead, "cancel")
    wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the effects to show")
    shown = _text(page, "confirm-cancel")
    assert view["agent"]["label"] in shown and "Its agent is stopped." in shown
    assert f"Its worktree at {worktree} is kept: it holds files that are not committed: notes.txt." in shown
    assert f"Its branch task/{bead} stays" in shown
    # One line for each effect, and the server's own list of them.
    effects = _js(page, "[...document.querySelectorAll('#confirm-cancel-effects li')].map((li) => li.textContent)")
    assert len(effects) == 4 and effects[1] == "It has no open pull request."
    # A dialog of the library, over the board: a point on the button that opened it is the dialog's now.
    assert _attr(page, "confirm-cancel", "role") == "dialog"
    covered = _js(
        page,
        f"(() => {{ const box = document.getElementById('{opener}').getBoundingClientRect();"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " return Boolean(at.closest('[data-base-ui-portal]')); })()",
    )
    assert covered, "the board behind the dialog still takes a press"
    # Reading is all that happened: nothing was posted that changes anything, and the task works on.
    settled(page)
    assert [body["bead"] for body in posts.made("/cancel-plan")] == [bead]
    assert posts.made("/act") == [] and _state(page, view["uid"]) == "working"
    assert seed.repos[0].tracker.bd.beads[bead]["status"] == "in_progress"


def test_cancel_of_a_plan_names_the_tickets_it_closes(board_at, seeded, posts, monkeypatch):
    seed = seeded()
    bead = seed.task("working")
    # The seed holds no plan, so its epic's read is the task's with the tickets a plan's would add
    # (act.cancel_plan, tests/av/act/plan_start_test.py), markup in a title kept as text.
    read = act.cancel_plan
    tickets = [{"id": "p-1.1", "title": "First <b>ticket</b>"}, {"id": "p-1.2", "title": "Second"}]
    monkeypatch.setattr(act, "cancel_plan", lambda project, b: read(project, b) | {"children": tickets})
    page, _, _ = _dialog(board_at, bead, "cancel")
    wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the effects to show")
    effects = _js(page, "[...document.querySelectorAll('#confirm-cancel-effects li')].map((li) => li.textContent)")
    assert effects[-1] == "Its live plan tickets are cancelled: p-1.1 (First <b>ticket</b>), p-1.2 (Second)."
    assert _js(page, "document.querySelector('#confirm-cancel-effects b') === null")


def test_confirm_cancel_cancels_once(board_at, seeded, posts):
    seed = seeded()
    bead, worktree = _dirty(seed)
    page, view, _ = _dialog(board_at, bead, "cancel")
    armed(page, "confirm-cancel-go")

    page("click", "#confirm-cancel-go")
    wait_for(lambda: _state(page, view["uid"]) == "cancelled", "the task to show Cancelled")
    wait_for(lambda: not _in_page(page, "confirm-cancel-go"), "the Confirm to go")
    assert posts.made("/act") == [{"repo": view["repo"], "bead": bead, "verb": "cancel"}]
    assert (
        _view(bead)["column"] == "done" and seed.repos[0].tracker.bd.beads[bead]["close_reason"] == board.CANCEL_REASON
    )
    # The server's answer, in place, with one button left: the dialog stays until it is closed.
    said = _text(page, "confirm-cancel-said")
    assert said.startswith(f"{bead} was cancelled.") and f"The worktree at {worktree} was kept" in said
    assert _attr(page, "confirm-cancel-said", "role") == "status"
    # A path the effects name copies at a press, and is no choice of the dialog's.
    assert _js(page, "[...document.querySelectorAll('#confirm-cancel button:not(.path-text)')].map((b) => b.textContent)") == ["Close"]
    assert _focused(page) == "confirm-cancel-keep", "the Confirm took the focus away with it"
    # Closed, the focus goes back to the board: the button that opened the dialog left with the task's state.
    page("click", "#confirm-cancel-keep")
    wait_for(lambda: not _in_page(page, "confirm-cancel"), "the dialog to close")
    assert _focused(page) not in ("BODY", "none"), "closing the dialog dropped the focus"


def test_dismissing_runs_nothing(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    working, review = seed.task("working"), seed.task("in_review")
    for bead, verb, confirm in ((working, "cancel", "confirm-cancel-go"), (review, "merge", "confirm-merge-go")):
        page, view, _ = _dialog(board_at, bead, verb)
        armed(page, confirm)
        was = _state(page, view["uid"])
        page("press", "Escape")
        wait_for(lambda verb=verb, page=page: not _in_page(page, f"confirm-{verb}"), f"the {verb} dialog to close")
        settled(page)
        assert _state(page, view["uid"]) == was
    assert posts.made("/act") == [] and posts.made("/merge") == [] and posts.made("/register") == []
    assert _merges(seed) == [] and _windows(page) == []


def test_confirm_ignores_a_click_already_on_its_way(board_at, seeded, posts):
    seed = seeded()
    bead = seed.task("working")
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    button = f"drawer-{view['short']}-action-cancel"
    wait_for(lambda: _in_page(page, button), "the drawer's Cancel")
    # A click that lands on Confirm the moment it is drawn.
    _js(
        page,
        "(() => { window.avClicked = 0; new MutationObserver(() => {"
        " const el = document.getElementById('confirm-cancel-go');"
        " if (el && !window.avClicked) { window.avClicked = [el.getAttribute('aria-disabled'), el.disabled,"
        " getComputedStyle(el).borderTopStyle, el.hasAttribute('data-held')]; el.click(); } })"
        ".observe(document.body, { childList: true, subtree: true }); return 1; })()",
    )
    page("click", f"#{button}")
    # The press found Confirm marked off and drawn so, filled and fainter while the list is read,
    # and still a stop of the keyboard.
    assert wait_for(lambda: _js(page, "window.avClicked"), "the early click") == ["true", False, "solid", True]
    settled(page)
    assert posts.made("/act") == [] and _state(page, view["uid"]) == "working"
    assert _attr(page, "confirm-cancel-go", "aria-busy") is None
    armed(page, "confirm-cancel-go")  # the guard ends, and Confirm stops saying it is off

    # The same button, pressed once the list has been there to read, cancels.
    page("click", "#confirm-cancel-go")
    wait_for(lambda: _state(page, view["uid"]) == "cancelled", "the task to show Cancelled")
    assert len(posts.made("/act")) == 1


def test_keep_working_closes_and_returns_focus(board_at, seeded, posts, gh):
    seed = seeded()
    for bead, verb, safe in (
        (seed.task("working"), "cancel", "Keep working"),
        (seed.task("in_review"), "merge", "Close"),
    ):
        page, view, opener = _dialog(board_at, bead, verb)
        keep = f"confirm-{verb}-keep"
        wait_for(lambda keep=keep, safe=safe, page=page: _text(page, keep) == safe, f"{safe} to show")
        was = _state(page, view["uid"])
        page("click", f"#{keep}")
        wait_for(lambda verb=verb, page=page: not _in_page(page, f"confirm-{verb}"), f"the {verb} dialog to close")
        wait_for(lambda opener=opener, page=page: _focused(page) == opener, f"the focus to return to {opener}")
        assert _state(page, view["uid"]) == was
    assert posts.made("/act") == [] and posts.made("/merge") == [] and _merges(seed) == []


def test_the_safe_choice_has_focus_first(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    for bead, verb, confirm in (
        (seed.task("working"), "cancel", "confirm-cancel-go"),
        (seed.task("in_review"), "merge", "confirm-merge-go"),
    ):
        page, view, opener = _dialog(board_at, bead, verb)
        keep = f"confirm-{verb}-keep"
        wait_for(lambda keep=keep, page=page: _focused(page) == keep, f"the focus on {keep}")
        # It stays there when the Confirm arrives; Enter then presses the choice that runs nothing.
        armed(page, confirm)
        assert _focused(page) == keep
        page("press", "Enter")
        wait_for(lambda verb=verb, page=page: not _in_page(page, f"confirm-{verb}"), f"the {verb} dialog to close")
        assert _focused(page) == opener
    settled(page)
    assert posts.made("/act") == [] and posts.made("/merge") == [] and _windows(page) == []


def test_no_confirm_before_the_effects_show(board_at, seeded, posts, gh):
    seed = seeded()
    # The first fetch still out: the dialog says what it reads, and offers one button.
    posts.hold("/cancel-plan")
    page, _, _ = _dialog(board_at, seed.task("working"), "cancel")
    wait_for(lambda: posts.made("/cancel-plan"), "the read to reach the server")
    settled(page)
    assert "Reading" in _text(page, "confirm-cancel-said")
    assert _js(page, "document.querySelectorAll('#confirm-cancel button').length") == 1
    posts.release()
    wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the Confirm once the effects show")

    # The first fetch failed: the dialog says so with the server's reason, as an alert, and no Confirm.
    posts.refuse("/pull", "gh could not read pull request #31")
    page, _, _ = _dialog(board_at, seed.task("in_review"), "merge")
    wait_for(lambda: "could not be read" in _text(page, "confirm-merge-said"), "the failed read to say so")
    assert "gh could not read pull request #31" in _text(page, "confirm-merge-said")
    assert _attr(page, "confirm-merge-said", "role") == "alert"
    assert _js(page, "[...document.querySelectorAll('#confirm-merge button')].map((b) => b.id)") == [
        "confirm-merge-keep"
    ]


def test_a_double_confirm_posts_once(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    twice = "(() => {{ const el = document.getElementById('{0}'); el.click(); el.click(); return 1; }})()"
    page, view, _ = _dialog(board_at, seed.task("working"), "cancel")
    armed(page, "confirm-cancel-go")
    posts.hold("/act")
    _js(page, twice.format("confirm-cancel-go"))
    wait_for(lambda: posts.made("/act"), "the Confirm to reach the server")
    # Pending, it says so in words and keeps the focus a press gave it.
    assert _attr(page, "confirm-cancel-go", "aria-busy") == "true" and _text(page, "confirm-cancel-go") == "Cancelling…"
    settled(page)
    posts.release()
    wait_for(lambda: _state(page, view["uid"]) == "cancelled", "the task to show Cancelled")
    assert len(posts.made("/act")) == 1

    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    _js(page, twice.format("confirm-merge-go"))
    wait_for(lambda: _windows(page), "the passkey window")
    settled(page)
    assert len(_windows(page)) == 1, "two presses opened two passkey windows"
    _use_passkey(page)
    wait_for(lambda: _state(page, view["uid"]) == "done", "the task to show Done")
    assert len(posts.made("/merge")) == 1 and len(_merges(seed)) == 1


# Merge.


def test_merge_needs_confirm_and_passkey(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    bead = seed.task("in_review")
    page, view, _ = _dialog(board_at, bead, "merge")
    armed(page, "confirm-merge-go")
    # The dialog alone merges nothing, and neither does its Confirm: the passkey is still to come.
    assert posts.made("/merge") == [] and _windows(page) == []
    page("click", "#confirm-merge-go")
    [window] = wait_for(lambda: _windows(page), "the passkey window")
    assert window["address"].startswith(f"http://localhost:{core.page_port()}/passkey/")
    wait_for(lambda: "passkey" in _text(page, "confirm-merge-said"), "the dialog to ask for the passkey")
    assert _attr(page, "confirm-merge-go", "aria-busy") == "true"
    settled(page)
    assert posts.made("/merge") == [] and _merges(seed) == [] and _state(page, view["uid"]) == "in_review"

    _use_passkey(page)
    wait_for(lambda: _state(page, view["uid"]) == "done", "the task to show Done")
    number = view["pr"]["number"]
    assert _merges(seed) == [["gh", "pr", "merge", str(number), "--merge", "--match-head-commit", HEAD]]
    [posted] = posts.made("/merge")
    assert (posted["bead"], posted["number"]) == (bead, number)
    assert window["address"].endswith(posted["ticket"])
    # The server's answer, in place, with no Confirm left.
    wait_for(lambda: not _in_page(page, "confirm-merge-go"), "the Confirm to go")
    assert _text(page, "confirm-merge-said").startswith(f"Merged pull request #{number}")
    assert _js(page, "[...document.querySelectorAll('#confirm-merge button')].map((b) => b.id)") == [
        "confirm-merge-keep"
    ]


# The passkey window as Chrome keeps it once the page cut its opener: the page may read and focus it,
# and a close of it is refused (Chrome logs "Unsafe attempt to initiate navigation" and closes nothing).
CUT_WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false, opener: window,"
    " refused: 0, focus() {}, close() { if (this.opener === null) this.refused += 1; else this.closed = true; } };"
    " window.opened.push(win); return win; }; 1"
)


def test_a_closed_merge_dialog_asks_its_passkey_window_for_nothing_it_may_not_do(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    page, _, _ = _dialog(board_at, seed.task("in_review"), "merge")
    _js(page, CUT_WINDOWS)
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: _windows(page), "the passkey window")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "confirm-merge"), "the dialog to close")
    assert _js(page, "window.opened.map((win) => win.refused)") == [0]
    assert _merges(seed) == []


def test_merge_without_a_passkey_offers_registration(board_at, seeded, posts, gh):
    seed = seeded()
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    wait_for(lambda: _in_page(page, "confirm-merge-register"), "Register a passkey")
    assert _text(page, "confirm-merge-register") == "Register a passkey"
    assert not _in_page(page, "confirm-merge-go")
    assert "none is registered" in _text(page, "confirm-merge-said")
    assert posts.made("/merge") == [] and _state(page, view["uid"]) == "in_review"


def test_registering_a_passkey_then_offers_confirm(board_at, seeded, posts, gh):
    seed = seeded()
    bead = seed.task("in_review")
    page, view, _ = _dialog(board_at, bead, "merge")
    armed(page, "confirm-merge-register")
    assert not passkey.registered()

    page("click", "#confirm-merge-register")
    _use_passkey(page, registers=True)
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge once a passkey is registered")
    assert passkey.registered() and not _in_page(page, "confirm-merge-register")
    assert _text(page, "confirm-merge-said") == "Passkey registered."
    assert posts.made("/merge") == [] and _merges(seed) == []

    # And that Confirm, with the passkey just registered, merges.
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: len(_windows(page)) == 2, "the passkey window for the merge")
    _use_passkey(page)
    wait_for(lambda: _state(page, view["uid"]) == "done", "the task to show Done")
    assert len(_merges(seed)) == 1


def test_merge_names_the_pull_request_first(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    posts.hold("/pull")
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    wait_for(lambda: posts.made("/pull"), "the read to reach the server")
    assert not _in_page(page, "confirm-merge-go") and not _in_page(page, "confirm-merge-pull")
    posts.release()
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
    facts = _js(page, "[...document.querySelectorAll('#confirm-merge-pull dd')].map((dd) => dd.textContent)")
    # The repo and number, the title as text with its markup unread, the base and the state.
    assert facts == [f"south/app #{view['pr']['number']}", "Draw <b>the</b> page", "main", "open"]
    assert _js(page, "document.querySelectorAll('#confirm-merge b').length") == 0
    assert _attr(page, "confirm-merge-go", "aria-describedby") == "confirm-merge-pull"
    repeated = _js(
        page,
        "(() => { const ids = [...document.querySelectorAll('[id]')].map((el) => el.id);"
        " return ids.filter((id, at) => ids.indexOf(id) !== at); })()",
    )
    assert repeated == []


def test_a_refused_merge_says_why_in_place(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    # The pull stops being mergeable between the dialog's read and its Confirm.
    gh["mergeable"] = "CONFLICTING"

    page("click", "#confirm-merge-go")
    _use_passkey(page)
    wait_for(lambda: posts.made("/merge"), "the merge to reach the server")
    wait_for(lambda: not _in_page(page, "confirm-merge-go"), "the Confirm to go")
    number = view["pr"]["number"]
    said = f"Nothing merged: GitHub says pull request #{number} is not mergeable (conflicting)."
    assert _text(page, "confirm-merge-said") == said
    assert _attr(page, "confirm-merge-said", "role") == "alert"
    assert _js(page, "[...document.querySelectorAll('#confirm-merge button')].map((b) => b.id)") == [
        "confirm-merge-keep"
    ]
    assert _merges(seed) == [] and _state(page, view["uid"]) == "in_review"
    # Said once, in the dialog: the same refusal is no toast behind it.
    assert said not in _text(page, "toasts")


def test_a_closed_passkey_window_merges_nothing(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: _windows(page), "the passkey window")

    # The owner closes the window and gives no passkey.
    _js(page, "window.opened.at(-1).close(); 1")
    wait_for(lambda: "No passkey was given" in _text(page, "confirm-merge-said"), "the dialog to say so")
    assert posts.made("/merge") == [] and _merges(seed) == [] and _state(page, view["uid"]) == "in_review"
    assert _attr(page, "confirm-merge-go", "aria-busy") is None and _text(page, "confirm-merge-go") == "Confirm merge"

    # Confirm merge again opens the window again, and the passkey given there merges once.
    page("click", "#confirm-merge-go")
    wait_for(lambda: len(_windows(page)) == 2, "the passkey window again")
    assert posts.made("/merge") == []
    _use_passkey(page)
    wait_for(lambda: _state(page, view["uid"]) == "done", "the task to show Done")
    assert len(posts.made("/merge")) == 1 and len(_merges(seed)) == 1


def test_a_refused_check_is_not_an_answer(board_at, seeded, posts, gh):
    """The dialog asks the server whether the passkey window answered. That question refused is no
    answer: with the window still open nothing that merges is posted and nothing says it merges.
    Refused again once the window closed, the dialog says that it could not ask; and when the
    question gets through after the window answered, the merge is posted once."""
    seed = seeded()
    _owner()
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    posts.refuse("/register", "the board is too busy to wait on a passkey")

    def waits() -> None:
        """The window is open and unanswered, and the dialog still waits on it: nothing merges."""
        assert _windows(page)[-1]["closed"] is False
        assert posts.made("/merge") == [] and _merges(seed) == [] and _state(page, view["uid"]) == "in_review"
        assert _attr(page, "confirm-merge-go", "aria-busy") == "true"
        assert _text(page, "confirm-merge-go") == "Waiting for your passkey…"
        assert "Merging" not in _text(page, "confirm-merge")

    page("click", "#confirm-merge-go")
    wait_for(lambda: posts.made("/register"), "the dialog to ask whether the window answered")
    settled(page)
    waits()

    # The owner closes the window. The dialog asks once more, is refused again, and says so.
    _js(page, "window.opened.at(-1).close(); 1")
    wait_for(lambda: "could not be asked" in _text(page, "confirm-merge-said"), "the dialog to say it could not ask")
    assert "the board is too busy to wait on a passkey" in _text(page, "confirm-merge-said")
    assert "nothing was merged" in _text(page, "confirm-merge-said").lower()
    assert _attr(page, "confirm-merge-said", "role") == "alert"
    assert len(posts.made("/register")) == 2 and posts.made("/merge") == [] and _merges(seed) == []

    # The pull request was read again: Confirm merge asks for the passkey over a new challenge.
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: len(_windows(page)) == 2, "the passkey window for the new challenge")
    wait_for(lambda: len(posts.made("/register")) == 3, "the dialog to ask about the new window")
    settled(page)
    waits()
    # The window answers and closes, and now the question gets through: one merge.
    posts.allow("/register")
    _use_passkey(page)
    wait_for(lambda: _state(page, view["uid"]) == "done", "the task to show Done")
    assert len(posts.made("/merge")) == 1 and len(_merges(seed)) == 1
    assert _windows(page)[1]["address"].endswith(posts.made("/merge")[0]["ticket"])


def test_a_passkey_that_runs_out_merges_nothing(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    page, view, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    [window] = wait_for(lambda: _windows(page), "the passkey window")
    _js(page, "window.opened.at(-1).close(); 1")
    wait_for(lambda: "No passkey was given" in _text(page, "confirm-merge-said"), "the dialog to say so")

    # The challenge's time runs out, moved here rather than waited for.
    ticket = window["address"].rpartition("/")[2]
    with passkey._LOCK:
        passkey._ISSUED[ticket].expires = 0
        passkey._LOCK.notify_all()
    wait_for(lambda: "its time ran out" in _text(page, "confirm-merge-said"), "the dialog to say the time ran out")
    assert posts.made("/merge") == [] and _merges(seed) == [] and _state(page, view["uid"]) == "in_review"
    # The pull request was read again: Confirm merge now asks for a passkey over a new challenge.
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: len(_windows(page)) == 2, "the passkey window for the new challenge")
    assert _windows(page)[1]["address"] != window["address"]


def test_merge_is_off_with_the_passkeys_reason(board_at, seeded, posts, gh, monkeypatch):
    seed = seeded()
    _owner()
    view = _view(seed.task("in_review"))
    page, _ = board_at(f"task={view['uid']}")
    button = f"drawer-{view['short']}-action-merge"
    wait_for(lambda: _in_page(page, button), "the drawer's Merge")
    # The server loses what checks a passkey after the board was drawn: the dialog's own read says so.
    monkeypatch.setattr(passkey, "available", lambda: passkey.RUNTIME)
    _js(page, WINDOWS)
    page("click", f"#{button}")
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
    assert _attr(page, "confirm-merge-go", "aria-disabled") == "true"
    assert _text(page, "confirm-merge-said") == passkey.RUNTIME
    assert _attr(page, "confirm-merge-go", "aria-describedby") == "confirm-merge-said"
    # Off, it still takes the keyboard's focus, and a press of it opens no window and posts nothing.
    assert _js(page, "document.getElementById('confirm-merge-go').disabled") is False
    outlast(page)
    page("click", "#confirm-merge-go")
    settled(page)
    assert _windows(page) == [] and posts.made("/merge") == [] and posts.made("/register") == []


# What binds every component of the board: the keyboard, the dialog's place, the contrast.


def test_tab_stays_inside_the_dialog(board_at, seeded, posts):
    """Real Tab and Shift+Tab presses go round the dialog's own buttons and never reach the board
    behind it; Esc closes it and the focus is back on the button that opened it."""
    seed = seeded()
    page, _, opener = _dialog(board_at, seed.task("working"), "cancel")
    armed(page, "confirm-cancel-go")
    # The worktree's path in the effects copies at a press: a stop of the dialog's own.
    inside = ["confirm-cancel-effect-2-path-0", "confirm-cancel-keep", "confirm-cancel-go"]
    for key in ("Tab", "Shift+Tab"):
        stops = []
        for _ in range(5):
            page("press", key)
            stops.append(_focused(page))
        assert set(stops) == set(inside), (key, stops)
        assert all(a != b for a, b in zip(stops, stops[1:], strict=False)), f"{key} stayed on one stop: {stops}"
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "confirm-cancel"), "the dialog to close")
    wait_for(lambda: _focused(page) == opener, "the focus to return to the opener")
    assert posts.made("/act") == []


def test_a_dialog_from_a_summary_returns_focus_to_the_card(board_at, seeded, posts, gh):
    """Merge pressed with the pointer in a card's summary: the summary closes when the dialog takes
    the focus, so the button that opened the dialog is gone. Esc and Close then leave the focus on
    the task's card, not on the page."""
    seed = seeded()
    view = _view(seed.task("in_review"))
    page, _ = board_at()
    card = f"card-{view['short']}"
    opener = f"{card}-action-merge"
    for how, close in (("Esc", ("press", "Escape")), ("Close", ("click", "#confirm-merge-keep"))):
        wait_for(lambda: _in_page(page, card), "the card")
        page("hover", f"#{card}")
        wait_for(lambda: _in_page(page, opener), "the summary's Merge")
        page("click", f"#{opener}")
        wait_for(lambda: _in_page(page, "confirm-merge-keep"), "the merge dialog")
        wait_for(lambda: not _in_page(page, opener), "the summary to close under the dialog")
        page(*close)
        wait_for(lambda: not _in_page(page, "confirm-merge"), "the dialog to close")
        assert _focused(page) == card, how
    assert posts.made("/merge") == [] and posts.made("/register") == []


def test_the_dialog_lies_inside_the_window(board_at, seeded, gh):
    """At a phone's width and a desktop's, each dialog lies wholly inside the window, is what is
    drawn at its own middle and at its buttons, and adds no sideways scroll."""
    seed = seeded()
    _owner()
    bead, _ = _dirty(seed)
    for task, verb, confirm in (
        (bead, "cancel", "confirm-cancel-go"),
        (seed.task("in_review"), "merge", "confirm-merge-go"),
    ):
        page, _, _ = _dialog(board_at, task, verb)
        wait_for(lambda confirm=confirm, page=page: _in_page(page, confirm), f"{confirm} to be offered")
        for width in (375, 1280):
            page("set", "viewport", str(width), "800")
            box = _js(
                page,
                f"(() => {{ const el = document.getElementById('confirm-{verb}'); const box = el.getBoundingClientRect();"
                " const on = (x, y) => el.contains(document.elementFromPoint(x, y));"
                " const buttons = [...el.querySelectorAll('button')].map((b) => b.getBoundingClientRect());"
                " return { left: box.left, top: box.top, right: box.right, bottom: box.bottom,"
                " wide: document.documentElement.clientWidth, high: document.documentElement.clientHeight,"
                " onTop: on(box.left + box.width / 2, box.top + box.height / 2)"
                " && buttons.every((b) => on(b.left + b.width / 2, b.top + b.height / 2)),"
                " inside: buttons.every((b) => b.left >= box.left && b.right <= box.right),"
                " scroll: [el.scrollWidth, el.clientWidth, document.documentElement.scrollWidth] }; })()",
            )
            where = (verb, width, box)
            assert box["left"] >= 0 and box["right"] <= box["wide"], where
            assert box["top"] >= 0 and box["bottom"] <= box["high"], where
            assert box["onTop"] and box["inside"], where
            assert box["scroll"][0] <= box["scroll"][1] and box["scroll"][2] <= box["wide"], where


# Every text of an open dialog, with the colour behind it, read as the page paints them: a colour
# is drawn on a canvas, so one written as a mix is measured as what it comes to.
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
  const texts = ".confirm-title, .confirm-task, .confirm-effects li, .confirm-facts dt, .confirm-facts dd,"
    + " .confirm-note, .confirm-said, .confirm button";
  return [...document.querySelectorAll(texts)].map((el) => {
    const [fg, bg] = [lum(rgba(getComputedStyle(el).color).slice(0, 3)), lum(behind(el))];
    return [(el.id || el.className) + ":" + el.textContent.slice(0, 16), (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)];
  });
})()"""


def test_every_text_keeps_its_contrast(board_at, seeded, posts, gh, monkeypatch):
    """In the dark and the light theme, 4.5:1 for each text of both dialogs, in each state they
    have: the effects with the Confirm of a cancel, a refusal, the pull request with Confirm merge,
    the Confirm that waits for the passkey, and the Confirm that is off."""
    seed = seeded()
    _owner()
    low: list[str] = []

    def measure(page, state: str, least: int) -> None:
        for theme in ("dark", "light"):
            page("set", "media", theme)
            found = _js(page, CONTRAST)
            assert len(found) >= least, (state, found)
            low.extend(f"{theme} {state} {name} {ratio:.2f}" for name, ratio in found if ratio < 4.5)

    page, _, _ = _dialog(board_at, seed.task("working"), "cancel")
    armed(page, "confirm-cancel-go")
    measure(page, "cancel", 9)
    posts.refuse("/act", "the task moved on")
    page("click", "#confirm-cancel-go")
    wait_for(lambda: _attr(page, "confirm-cancel-said", "role") == "alert", "the refusal")
    measure(page, "refused", 7)

    page, _, _ = _dialog(board_at, seed.task("in_review"), "merge")
    armed(page, "confirm-merge-go")
    measure(page, "merge", 14)
    page("click", "#confirm-merge-go")
    wait_for(lambda: _attr(page, "confirm-merge-go", "aria-busy") == "true", "the Confirm to wait")
    measure(page, "waiting", 14)

    monkeypatch.setattr(passkey, "available", lambda: passkey.RUNTIME)
    page, _, _ = _dialog(board_at, seed.task("in_review"), "merge")
    wait_for(lambda: _attr(page, "confirm-merge-go", "aria-disabled") == "true", "the Confirm that is off")
    measure(page, "off", 14)
    assert low == [], low
