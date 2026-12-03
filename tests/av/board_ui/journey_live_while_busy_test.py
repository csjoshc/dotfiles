"""A live change arrives while the user is busy, in a real Chrome driven by agent-browser: text half
typed in the filter, in Reply, in New task and in quick-add; the board and the List scrolled; a
summary, a select, a dialog and the attention panel open; a selection; words selected in the drawer.
Each is as it was once the change shows, and a burst of fifty changes lands whole.
The user's part is real keystrokes, clicks and a pointer; the change is never made through the page:
it is the seed's tracker (a title, a close, a new task) or its fake agent (a turn that ends, a tool
call renamed, a message), published as the server publishes its own looks at a board.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
from collections import Counter
from types import SimpleNamespace

import pytest
from avlib import acp, act, views
from avlib.act import refresher
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for
from fake_acp import FakeAgent


class Gap(AssertionError):
    """A check of something the plan names and the board does not do yet. The test that holds one is
    marked as an expected failure for this error alone, so every other check of it still fails it."""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def posts():
    """How many posts the page made to each route of the board: `routes()`. A live change posts
    nothing, and neither does what it leaves alone."""
    seen: list[str] = []
    routes = {route: answer for route, answer in shell._POSTS.items() if route != "/theme"}

    def recorded(route):
        def answer(row, body):
            seen.append(route)
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(routes=lambda: dict(Counter(seen)))
    finally:
        shell._POSTS.update(routes)


# Reading the page.


def _seen(page, selector: str) -> bool:
    """Whether the element is in the page and drawn."""
    return _js(page, f"document.querySelector({json.dumps(selector)})?.checkVisibility() === true")


def _mark(page, selector: str) -> None:
    """Leave a mark on the element as it is drawn now: an element drawn anew in its place has none."""
    _js(page, f"document.querySelector({json.dumps(selector)}).avKept = 'marked'; 1")


def _marked(page, selector: str) -> bool:
    return _js(page, f"document.querySelector({json.dumps(selector)})?.avKept === 'marked'")


def _field(page, selector: str) -> dict:
    """What a text field holds for the person typing in it: its text, its caret, whether it has the
    focus, and whether its element is still the one typed in."""
    return _js(
        page,
        f"""((el) => el && {{ text: el.value, caret: [el.selectionStart, el.selectionEnd],
          focused: document.activeElement === el, same: el.avKept === "marked" }})(
          document.querySelector({json.dumps(selector)}))""",
    )


def _types(page, selector: str, text: str, back: int) -> dict:
    """Click a text field, type `text` with real keystrokes and step the caret `back` characters to
    the left, inside the text. Answers what the field then holds, which is as typed."""
    page("click", selector)
    page("keyboard", "type", text)
    for _ in range(back):
        page("press", "ArrowLeft")
    _mark(page, selector)
    held, caret = _field(page, selector), len(text) - back
    assert held == {"text": text, "caret": [caret, caret], "focused": True, "same": True}, held
    return held


def _card(page, short: str) -> tuple | None:
    """Where the task's card sits and the state it carries, as (column, state); None while the page
    draws no card for it."""
    found = _js(
        page,
        f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
    )
    return tuple(found) if found else None


def _titled(page, title: str) -> tuple | None:
    """The same of the card that shows this title: how a card that arrived is found, before the
    test knows what the server calls it."""
    found = _js(
        page,
        "(() => { const el = [...document.querySelectorAll('.card')].find((card) =>"
        f" card.querySelector('.card-title').textContent === {json.dumps(title)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
    )
    return tuple(found) if found else None


def _counts(page) -> dict[str, int]:
    """The count each column's head reads."""
    count = "(el) => [el.dataset.col, Number(el.querySelector('.col-count').textContent)]"
    return _js(page, f"Object.fromEntries([...document.querySelectorAll('.col-head')].map({count}))")


def _chip(page, drawer: str) -> str:
    """The label the drawer's head shows for its task."""
    return _js(page, f"document.querySelector('#{drawer}-head .drawer-chip')?.textContent ?? ''")


def _top(page, element_id: str) -> float:
    """How far down the window the element's top edge is, in pixels."""
    return _js(page, f"document.getElementById({json.dumps(element_id)}).getBoundingClientRect().top")


# The seed, and the changes that reach the page live.


def _views() -> dict[str, dict]:
    """Every task's view by its bead, as the board's API answers them now."""
    return {view["id"]: view for view in views.snapshot(joined.gather())["tasks"]}


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return _views()[bead]


def _beads(repo) -> list[str]:
    """The repo's beads in the order its tracker made them."""
    return list(repo.tracker.bd.beads)


def _looks(repo) -> None:
    """Have the server look at the repo's board again and publish what changed, as it does when an
    agent or a watcher tells it the board moved: one look at a time, behind any that still runs."""
    refresher.changed(repo.project)


def _holds(fake, process) -> str:
    """A turn that works until the test releases it, or until it is cancelled."""
    fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "on it"}})
    return fake.held()


def _working(seed, title: str, **fields: str) -> tuple[str, FakeAgent]:
    """A new task of the first repo whose agent works and holds its turn: the bead and its fake
    agent, once the board shows it Working. Its agent's changes reach the board as the server's do."""
    repo = seed.repos[0]
    bead = repo.tracker.bd.create(title, **fields)
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", turns={"HOLD": _holds})
    assert act.step(repo.project, "start", bead, changed=refresher.changed).done
    seed.until(f"{bead} works", lambda: acp.held(repo.project).get(bead, {}).get("status") == "working")
    wait_for(lambda: _view(bead)["state"] == "working", f"the board to show {bead} Working")
    return bead, fake


# Driving the page.


def _board(board_at, fragment: str = "", **seed):
    """Open the board in a window wide enough for five columns beside a drawer, once it has
    loaded: the page."""
    page, _ = board_at(fragment, **seed)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "window.__board ? window.__board.getState().tasks.length > 0 : false"), "the board")
    return page


def _open(page, short: str) -> str:
    """Click the task's card, which selects it and opens its drawer: the drawer's id, once its
    actions are drawn, with the pointer taken off the card."""
    wait_for(lambda: _in_page(page, f"card-{short}"), f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"summary-{short}"), f"the summary of card-{short} to close")
    return drawer


# Text half typed.


def test_typing_in_the_filter_survives_a_change(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=6)
    repo = seed.repos[0]
    changed = _view(_beads(repo)[2])
    page = _board(board_at)
    # Half of "task", which every title holds: every card stays, and the caret is inside the text.
    before = _types(page, "#filter-input", "tas", back=1)
    wait_for(lambda: "q=tas" in page("get", "url")["url"], "the filter text to reach the address")
    address = page("get", "url")["url"]

    repo.tracker.bd.beads[changed["id"]]["title"] = "Seed task three"
    _looks(repo)
    wait_for(lambda: "Seed task three" in _text(page, f"card-{changed['short']}"), "the card to show its new title")
    assert _field(page, "#filter-input") == before
    assert page("get", "url")["url"] == address and posts.routes() == {}
    # The next letter lands where the caret was left.
    page("keyboard", "type", "x")
    assert _field(page, "#filter-input")["text"] == "taxs"
