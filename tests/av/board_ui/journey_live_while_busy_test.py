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
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from avlib import acp, act, board, views
from avlib.routes import board_events, board_posts, board_repos, shell
from browser_support import AGENT_BROWSER, drag, wait_for
from fake_acp import FakeAgent

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# How long a dialog's Confirm takes no press after it shows, in seconds: the dialog is read first.
GUARD = 0.6


class Gap(AssertionError):
    """A check of something the plan names and the board does not do yet. The test that holds one is
    marked as an expected failure for this error alone, so every other check of it still fails it."""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])
    acp.listen(board_events.activity)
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


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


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
    return {view["id"]: view for view in views.snapshot(board_repos.gather())["tasks"]}


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return _views()[bead]


def _beads(repo) -> list[str]:
    """The repo's beads in the order its tracker made them."""
    return list(repo.tracker.bd.beads)


def _looks(repo) -> None:
    """Have the server look at the repo's board again and publish what changed, as it does when an
    agent or a watcher tells it the board moved: one look at a time, behind any that still runs."""
    board_posts.board_changed(repo.project)


def _todays_clock(repo) -> None:
    """Move an empty repo's tracker to the real time. The seed's tracker stands at a fixed day and
    the page's Done column shows a week back from the browser's clock, so a task closed in a test
    would leave that week as the real days pass. Only for a repo seeded with no task."""
    bd = repo.tracker.bd
    assert not bd.beads, "the tracker already holds tasks stamped at its fixed day"
    bd.pass_time(seconds=(datetime.now(UTC) - bd.now).total_seconds())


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
    assert act.step(repo.project, "start", bead, changed=board_posts.board_changed).done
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
    page.shot("board-loaded")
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
    page.shot("drawer-open")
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
    page.shot("card-retitled")
    assert _field(page, "#filter-input") == before
    assert page("get", "url")["url"] == address and posts.routes() == {}
    # The next letter lands where the caret was left.
    page("keyboard", "type", "x")
    assert _field(page, "#filter-input")["text"] == "taxs"


def test_typing_a_reply_survives_its_tasks_change(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    bead, fake = _working(seed, "HOLD the parser tests")
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    area = f"#{drawer}-reply .reply-text"
    before = _types(page, area, "skip the slow suite for now", back=8)
    assert _card(page, short) == ("working", "working")

    # Its agent's turn ends: the task waits on the owner now.
    fake.release()
    wait_for(lambda: _card(page, short) == ("needs_you", "needs_you"), "the card to move to Needs you")
    wait_for(lambda: _chip(page, drawer) == "Needs you", "the drawer to follow")
    page.shot("drawer-needs-you")
    assert _field(page, area) == before
    assert posts.routes() == {} and len(fake.prompts()) == 1


def test_a_reply_outlives_the_right_to_send_it(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    bead, fake = _working(seed, "HOLD the parser tests")
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    area, send = f"#{drawer}-reply .reply-text", f"#{drawer}-reply .reply-send"
    text = "one more thing before you finish"
    before = _types(page, area, text, back=6)
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is False

    # The task is closed in the tracker, as a landing elsewhere leaves it: Done offers no reply.
    assert repo.tracker.bd.run(["bd", "close", bead, "--reason", "landed elsewhere"]) == 0
    _looks(repo)
    wait_for(lambda: _chip(page, drawer) == "Done", "the drawer to show Done")
    page.shot("drawer-done")
    left = _field(page, area)
    assert left["text"] == before["text"] == text
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is True
    assert "this task offers no reply" in _text(page, f"{drawer}-reply")
    # The text can still be selected, whole, to take it elsewhere: a drag from the box's first
    # corner to its last.
    box = page("get", "box", area)
    first = (int(box["x"]) + 2, int(box["y"]) + 2)
    drag(page, first, (int(box["x"] + box["width"]) - 2, int(box["y"] + box["height"]) - 2))
    held = _field(page, area)
    assert (held["text"], held["caret"], held["focused"]) == (text, [0, len(text)], True)
    assert posts.routes() == {} and len(fake.prompts()) == 1
    # And the change left the person typing where they were: the same box, focused, the caret in place.
    if left != before:
        raise Gap(f"the reply box held {before} and was left as {left}")


def test_typing_a_new_task_survives_changes(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    changed = _view(_beads(repo)[0])
    page = _board(board_at)
    page("click", "#header-new-task")
    wait_for(lambda: _js(page, "document.querySelectorAll('#new-task-agent option').length > 0"), "the dialog's plan")
    page.shot("new-task-dialog")
    title = _types(page, "#new-task-title", "Write the release notes", back=0)
    details = _types(page, "#new-task-details", "Start from the changelog", back=9)
    read = posts.routes()

    # A task is renamed and another arrives, behind the open dialog.
    repo.tracker.bd.beads[changed["id"]]["title"] = "Seed task one"
    repo.tracker.bd.create("Arrives behind the dialog")
    _looks(repo)
    wait_for(lambda: "Seed task one" in _text(page, f"card-{changed['short']}"), "the renamed card")
    page.shot("card-renamed")
    wait_for(lambda: _titled(page, "Arrives behind the dialog") == ("todo", "ready"), "the new card")
    assert _seen(page, "#new-task-dialog")
    assert _field(page, "#new-task-details") == details
    assert _field(page, "#new-task-title") == title | {"focused": False}
    # Nothing was created by the page, and the dialog asked the server nothing more.
    assert posts.routes() == read and "/create" not in read
    assert not [argv for _, argv in repo.tracker.calls if argv[:2] == ["bd", "create"]]
    assert len(_beads(repo)) == 4


def test_the_quick_add_keeps_focus_when_cards_arrive(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    page = _board(board_at)
    before = _types(page, "#col-todo-quickadd-input", "Draft the changelog", back=4)

    repo.tracker.bd.create("Arrives in To do")
    _looks(repo)
    wait_for(lambda: _titled(page, "Arrives in To do") == ("todo", "ready"), "the new card in To do")
    page.shot("quick-added")
    assert _field(page, "#col-todo-quickadd-input") == before
    assert posts.routes() == {}


# The place on the page.


def test_the_board_does_not_jump_when_cards_move_above(board_at, seeded):
    seed = seeded(repos=1, tasks=60)
    repo = seed.repos[0]
    bd = repo.tracker.bd
    page = _board(board_at)
    page("mouse", "move", "300", "500")
    page("mouse", "wheel", "1200")
    # The card at the top of the window: the first one whose top edge is inside the view.
    at_top = (
        "(() => { const top = document.querySelector('.board-view').getBoundingClientRect().top;"
        " const cards = [...document.querySelectorAll('#col-todo .card')];"
        " const at = cards.findIndex((el) => el.getBoundingClientRect().top >= top);"
        " return at > 5 ? { id: cards[at].id, above: cards.slice(0, at).map((el) => el.id) } : null; })()"
    )
    found = wait_for(lambda: _js(page, at_top), "the board to scroll down its To do column")
    page.shot("todo-scrolled")
    watched, before = found["id"], _top(page, found["id"])
    beads = {f"card-{view['short']}": bead for bead, view in _views().items()}

    # Two cards above it leave To do, as their work lands, and a new card arrives.
    gone = [found["above"][1], found["above"][4]]
    for card in gone:
        assert bd.run(["bd", "close", beads[card], "--reason", "landed on main"]) == 0
    bd.create("Arrives while the board is scrolled")
    _looks(repo)
    wait_for(lambda: not any(_in_page(page, card) for card in gone), "the two cards to leave To do")
    wait_for(lambda: _titled(page, "Arrives while the board is scrolled") == ("todo", "ready"), "the new card")
    assert _top(page, watched) == pytest.approx(before, abs=1)
    assert _js(page, at_top)["id"] == watched


def test_the_list_does_not_jump(board_at, seeded):
    seed = seeded(repos=1, tasks=1000)
    repo = seed.repos[0]
    page = _board(board_at, "view=list")
    wait_for(lambda: _js(page, "document.querySelectorAll('.list-row').length") > 0, "the first rows")
    _js(page, "(() => { const box = document.querySelector('[data-virtuoso-scroller]');"
              " box.scrollTop = box.scrollHeight / 2; return 1; })()")
    # The row at the top of the window, under the table's head, and the row just above it.
    at_top = (
        "(() => { const head = document.querySelector('#list-table thead').getBoundingClientRect().bottom;"
        " const rows = [...document.querySelectorAll('.list-row')];"
        " const at = rows.findIndex((el) => el.getBoundingClientRect().top >= head);"
        " const index = at > 0 ? Number(rows[at].dataset.index) : 0;"
        " return index > 300 ? { id: rows[at].id, above: rows[at - 1].id } : null; })()"
    )
    found = wait_for(lambda: _js(page, at_top), "the List to show its middle")
    page.shot("list-middle")
    watched, before = found["id"], _top(page, found["id"])
    above = next(bead for bead, view in _views().items() if f"row-{view['short']}" == found["above"])

    repo.tracker.bd.beads[above]["title"] = "Renamed above the window"
    _looks(repo)
    wait_for(lambda: "Renamed above the window" in _text(page, found["above"]), "the row above to show the change")
    assert _top(page, watched) == pytest.approx(before, abs=1)
    assert _js(page, at_top) == found


def test_done_stays_unfolded(board_at, seeded):
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    _todays_clock(repo)
    finishing, _other = (repo.tracker.bd.create(title) for title in ("Land the parser fix", "Review the docs"))
    board.refresh(repo.project)
    short = _view(finishing)["short"]
    page = _board(board_at)
    page("click", "#col-done-fold")
    wait_for(lambda: _attr(page, "col-done-fold", "aria-expanded") == "true", "Done to unfold")
    assert _card(page, short) == ("todo", "ready")

    assert repo.tracker.bd.run(["bd", "close", finishing, "--reason", "landed on main"]) == 0
    _looks(repo)
    wait_for(lambda: _card(page, short) == ("done", "done"), "the finished task's card in Done")
    page.shot("done-unfolded")
    assert _attr(page, "col-done-fold", "aria-expanded") == "true" and _text(page, "col-done-fold") == "fold"
    assert _counts(page) == {"todo": 1, "working": 0, "needs_you": 0, "in_review": 0, "done": 1}


def test_graph_nodes_hold_their_place(board_at, seeded):
    seed = seeded(repos=1, tasks=6)
    repo = seed.repos[0]
    bd = repo.tracker.bd
    first, second, third, fourth, *_ = _beads(repo)
    bd.block(second, first)
    bd.block(third, second)
    bd.block(fourth, first)
    board.refresh(repo.project)
    changed = _view(first)
    page = _board(board_at, "view=graph")
    places = (
        "Object.fromEntries([...document.querySelectorAll('.graph-node')].map((el) => {"
        " const box = el.getBoundingClientRect(); return [el.id, [box.left, box.top, box.width, box.height]]; }))"
    )
    before = wait_for(lambda: len(found := _js(page, places)) == 6 and found, "the six nodes")
    page.shot("graph-nodes")
    assert len({tuple(box[:2]) for box in before.values()}) == 6
    edges = _js(page, "[...document.querySelectorAll('.graph-edge')].map((el) => [el.id, el.getAttribute('d')])")
    assert len(edges) == 3

    # One task is claimed outside the board: its state changes, and nothing it waits on does.
    assert bd.run(["bd", "update", first, "--status", "in_progress", "--assignee", "quinn"]) == 0
    _looks(repo)
    node = f"node-{changed['short']}"
    wait_for(lambda: _attr(page, node, "data-state") == "held", "the node to show its new state")
    assert _js(page, places) == before
    assert _js(page, "[...document.querySelectorAll('.graph-edge')].map((el) => [el.id, el.getAttribute('d')])") == edges


# What is open.


def test_an_open_summary_follows_its_card(board_at, seeded):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    # The fake's WAIT turn runs a tool call it names, and holds: the label is that call's.
    bead = repo.tracker.bd.create("WAIT for the parser tests")
    assert act.step(repo.project, "start", bead, changed=board_posts.board_changed).done
    wait_for(lambda: _view(bead)["label"] == "Working: Run the tests again", "the board to show the task Working")
    short, fake = _view(bead)["short"], seed.agents[bead]
    page = _board(board_at)
    label = f"#summary-{short} .summary-label"
    page("hover", f"#card-{short}")
    wait_for(lambda: _seen(page, label), "the card's summary")
    page.shot("card-summary")
    assert _js(page, f"document.querySelector({json.dumps(label)}).textContent") == "Working: Run the tests again"
    _mark(page, f"#summary-{short}")

    fake.update(fake.process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "title": "Run them a third time"})
    wait_for(
        lambda: _js(page, f"document.querySelector({json.dumps(label)})?.textContent") == "Working: Run them a third time",
        "the open summary to show the new label",
    )
    assert _marked(page, f"#summary-{short}") and _seen(page, f"#summary-{short}")
    assert _card(page, short) == ("working", "working")


def test_the_selection_survives_moves(board_at, seeded):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    needed, needed_agent = _working(seed, "HOLD the schema change")
    chosen, chosen_agent = _working(seed, "HOLD the migration that needs it")
    # The second waits on the first: the board learns it at the first agent's next change.
    repo.tracker.bd.block(chosen, needed)
    _looks(repo)
    wait_for(lambda: _view(chosen)["needs"] == [_view(needed)["uid"]], "the board to show what it waits on")
    selected, tagged = _view(chosen), _view(needed)
    page = _board(board_at)
    drawer = _open(page, selected["short"])
    relation = f"card-{tagged['short']}-relation"
    wait_for(lambda: _text(page, relation) == "needs", "the prerequisite's tag")
    page.shot("prerequisite-tag")
    shown = "[...document.querySelectorAll('.card.selected')].map((el) => el.id)"
    bar = _text(page, "selection-bar")
    assert _js(page, shown) == [f"card-{selected['short']}"]
    assert selected["id"] in bar and "1 prerequisite" in bar and "0 dependents" in bar
    assert _card(page, selected["short"]) == _card(page, tagged["short"]) == ("working", "working")

    # Both agents' turns end: both cards move to Needs you.
    needed_agent.release()
    chosen_agent.release()
    for short in (selected["short"], tagged["short"]):
        wait_for(lambda short=short: _card(page, short) == ("needs_you", "needs_you"), f"card-{short} to move")
    assert _js(page, shown) == [f"card-{selected['short']}"]
    assert _text(page, relation) == "needs" and _text(page, "selection-bar") == bar
    assert _js(page, "[...document.querySelectorAll('.card-relation')].filter((el) => el.textContent).length") == 1
    assert _in_page(page, drawer) and _js(page, "window.__board.getState().selected") == selected["uid"]


def test_focus_stays_in_the_drawer_when_its_button_goes(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    bead = repo.tracker.bd.create("HOLD the docs build")
    seed.agents[bead] = FakeAgent(session=f"sess-{bead}", turns={"HOLD": _holds})
    board.refresh(repo.project)
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    start = f"{drawer}-action-start"
    # Tab, from where the drawer's opening left the focus, to its Start.
    focused = "document.activeElement?.id ?? ''"
    for _ in range(8):
        if _js(page, focused) == start:
            break
        page("press", "Tab")
    assert _js(page, focused) == start

    # The task is started from elsewhere, and Start leaves the bar under the focus.
    assert act.step(repo.project, "start", bead, changed=board_posts.board_changed).done
    wait_for(lambda: not _in_page(page, start), "Start to leave the bar")
    wait_for(lambda: _chip(page, drawer) == "Working", "the drawer to show Working")
    page.shot("drawer-working")
    inside = "document.querySelector('.drawer').contains(document.activeElement)"
    assert _js(page, inside) and _js(page, "document.activeElement !== document.body")
    assert "/act" not in posts.routes()


def test_an_open_select_stays_open(board_at, seeded):
    seed = seeded(repos=2, tasks=3)
    north = seed.repos[0]
    page = _board(board_at)
    menu = "#filter-repo-menu"
    page("click", "#filter-repo")
    wait_for(lambda: _seen(page, menu), "the repo select's list")
    page.shot("repo-select-open")
    options = f"[...document.querySelectorAll({json.dumps(menu + ' [data-value]')})].map((el) => el.textContent)"
    before = _js(page, options)
    assert before[:2] == ["All repos", "north (3)"] and len(before) == 3
    _mark(page, menu)

    north.tracker.bd.create("Arrives while the list is open")
    _looks(north)
    wait_for(lambda: _js(page, options)[1] == "north (4)", "the open list's count to follow")
    assert _js(page, options) == ["All repos", "north (4)", before[2]]
    assert _seen(page, menu) and _marked(page, menu)
    # The list still takes its pick: the board narrows to the repo chosen.
    page("click", f"{menu} [data-value='north']")
    wait_for(lambda: "repo=north" in page("get", "url")["url"], "the pick to filter the board")
    assert _titled(page, "Arrives while the list is open") == ("todo", "ready")


def test_an_open_dialog_keeps_what_it_showed(board_at, seeded, posts):
    seed = seeded(repos=1, tasks=3)
    repo = seed.repos[0]
    bead, _fake = _working(seed, "HOLD the parser tests")
    other = _view(_beads(repo)[0])
    page = _board(board_at)
    drawer = _open(page, _view(bead)["short"])
    page("click", f"#{drawer}-action-cancel")
    wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the dialog to list what a cancel does")
    page.shot("cancel-dialog")
    time.sleep(GUARD + 0.2)
    shown = _text(page, "confirm-cancel")
    assert "Its agent is stopped." in shown and "Confirm cancel" in shown
    _mark(page, "#confirm-cancel")
    focused = _js(page, "document.activeElement.id")

    other_title = "Renamed behind the dialog"
    repo.tracker.bd.beads[other["id"]]["title"] = other_title
    _looks(repo)
    wait_for(lambda: other_title in _text(page, f"card-{other['short']}"), "the other card to show its new title")
    assert _text(page, "confirm-cancel") == shown and _marked(page, "#confirm-cancel")
    assert _js(page, "document.activeElement.id") == focused == "confirm-cancel-keep"
    # The dialog read what a cancel does once, and nothing ran: the task works on.
    assert posts.routes() == {"/cancel-plan": 1}
    assert _view(bead)["state"] == "working"


def test_findings_change_while_the_panel_is_open(board_at, seeded):
    seed = seeded(repos=1, tasks=2)
    repo = seed.repos[0]
    bd = repo.tracker.bd
    # One finding to open the panel on: a task closed so long ago that the sweep names it.
    old = bd.create("Archive the ancient work")
    assert bd.run(["bd", "close", old, "--reason", "landed long ago"]) == 0
    bd.beads[old]["closed_at"] = (bd.now - timedelta(days=91)).isoformat()
    board.refresh(repo.project)
    page = _board(board_at)
    wait_for(lambda: _attr(page, "header-attention", "data-count") == "1", "the one finding counted")
    page("click", "#header-attention")
    wait_for(lambda: _seen(page, "#attention-panel"), "the attention panel")
    page.shot("attention-panel")
    rows = "[...document.querySelectorAll('#attention-panel .attention-row')].map((el) => el.dataset.rule)"
    assert _js(page, rows) == ["old-closed"]
    _mark(page, "#attention-panel")

    # A task whose ticket file is gone: a new finding, with no fix a press could run.
    lost = bd.create("Track the ticket that is gone", spec_id="tickets/gone.md")
    _looks(repo)
    wait_for(lambda: len(_js(page, rows)) == 2, "the panel to list the new finding")
    assert sorted(_js(page, rows)) == ["missing-ticket", "old-closed"]
    row = _js(page, "document.querySelector('#attention-panel [data-rule=missing-ticket]').textContent")
    assert lost in row and "tickets/gone.md, names no file in the project" in row and "Needs a decision." in row
    assert _seen(page, "#attention-panel") and _marked(page, "#attention-panel")
    assert _attr(page, "header-attention", "data-count") == "2"
    assert _attr(page, "header-attention", "aria-expanded") == "true"


def test_a_text_selection_survives_activity(board_at, seeded):
    seed = seeded(repos=1, tasks=3)
    bead, fake = _working(seed, "HOLD the parser tests", description="The parser drops the last token of a line.")
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    words = f"#{drawer}-description .drawer-render p"
    wait_for(lambda: _seen(page, words), "the description")
    # A drag across the first half of the line selects its words.
    box = page("get", "box", words)
    middle = int(box["y"] + box["height"] / 2)
    drag(page, (int(box["x"]) + 1, middle), (int(box["x"] + box["width"] / 3), middle))
    selection = (
        "((sel) => ({ text: sel.toString(), from: sel.anchorOffset, to: sel.focusOffset,"
        f" inside: document.querySelector({json.dumps(words)}).contains(sel.anchorNode) }}))(getSelection())"
    )
    before = _js(page, selection)
    assert before["inside"] and len(before["text"].split()) >= 2, before
    assert "The parser drops the last token of a line.".startswith(before["text"])

    fake.update(fake.process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": " still at it"}})
    feed = f"[...document.querySelectorAll('#{drawer}-activity .feed-line')].map((el) => el.textContent).join(' ')"
    wait_for(lambda: "still at it" in _js(page, feed), "the feed to show the new entry")
    page.shot("feed-entry")
    assert _js(page, selection) == before


# A burst.


def test_a_burst_of_changes_lands_whole(board_at, seeded):
    seed = seeded(repos=2, tasks=40)
    north, south = seed.repos
    page = _board(board_at)
    plain = _beads(north)
    stopped, cancelled = seed.task("stopped"), seed.task("cancelled")
    wait_for(lambda: sum(_counts(page).values()) == len(plain) + len(_beads(south)), "every task to be counted")
    was = _counts(page)

    # Fifty changes in the trackers of both repos, then one look at each: fifty events at once.
    bd = north.tracker.bd
    for bead in plain[:18]:
        assert bd.run(["bd", "close", bead, "--reason", "landed on main"]) == 0
    for bead in plain[18:26]:
        assert bd.run(["bd", "update", bead, "--status", "in_progress", "--assignee", "quinn"]) == 0
    for bead in plain[26:34]:
        bd.beads[bead]["title"] = f"Renamed in the burst, {bead}"
    made = [f"Arrives in the burst {n}" for n in range(14)]
    for title in made:
        bd.create(title)
    assert south.tracker.bd.run(["bd", "close", stopped, "--reason", "landed on main"]) == 0
    assert south.tracker.bd.run(["bd", "reopen", cancelled]) == 0
    _looks(north)
    _looks(south)

    def server() -> dict[str, int]:
        held = Counter(view["column"] for view in views.snapshot(board_repos.gather())["tasks"])
        return {column: held[column] for column in was}

    wait_for(lambda: _counts(page) == server(), "every column's count to equal the server's")
    page.shot("counts-settled")
    now = _counts(page)
    assert now["done"] == was["done"] + 18 and sum(now.values()) == sum(was.values()) + 14
    assert now["needs_you"] == was["needs_you"] - 1
    # Every card of a column that draws its cards is there once, the new ones and the renamed too.
    cards = _js(page, "[...document.querySelectorAll('.card')].map((el) => el.id)")
    assert len(cards) == len(set(cards)) == sum(now.values()) - now["done"]
    ids = _js(page, "[...document.querySelectorAll('[id]')].map((el) => el.id)")
    assert len(ids) == len(set(ids))
    assert all(_titled(page, title) == ("todo", "ready") for title in made)
    renamed = _view(plain[26])
    assert _text(page, f"card-{renamed['short']}").endswith(f"Renamed in the burst, {plain[26]}")
    assert _text(page, "filter-totals") == f"{sum(now.values())} of {sum(now.values())} tasks"
