"""Browser tests for the board's task drawer (the ``board`` fixture from ``conftest``).

The drawer shows one task beside the board: the board keeps its filter, its scroll and its
selection, so the view's ids stay stable between checks (each test holds its own browser).
"""

import re
import threading

import pytest
from avlib import board, core
from avlib.routes import board_api, board_stream, shell
from board_ui_support import contrast as _contrast
from board_ui_support import dispatch as _dispatch
from board_ui_support import ground_pair as _ground
from board_ui_support import (
    in_page as _there,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import register_owner as _owner
from board_ui_support import repo_of as _repo
from board_ui_support import store_state as _state
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import tasks as _tasks
from board_ui_support import view_of as _view_of
from board_waits import settled
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _text(page, element_id):
    return _js(page, f"document.getElementById({element_id!r})?.innerText ?? ''")


def _fragment(page):
    return _js(page, "location.hash")



def _drawer(page, view):
    """Wait for the task's drawer and hand back its part prefix."""
    root = f"drawer-{view['short']}"
    wait_for(lambda: _there(page, root), f"the {root} drawer to open")
    return root


def _refresh(repo):
    board.refresh(repo.project)
    board_stream.watched(repo.project)


def _tabs(page):
    return page("tab", "list")["tabs"]


def test_a_card_opens_the_drawer(board_at):
    page, seed = board_at()
    page("set", "viewport", "1280", "800")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(lambda: f"task={view['uid']}" in _fragment(page), "the address to name the task")
    width = _js(page, f"document.getElementById({root!r}).getBoundingClientRect().width")
    assert width == pytest.approx(1280 * 0.4, abs=2)


def test_bead_markup_never_runs(board_at):
    page, seed = board_at()
    repo = seed.repos[0]
    bead = seed.task("ready")
    repo.tracker.bd.beads[bead]["description"] = (
        "Before.\n\n<script>window.avRan='s'</script><img src=\"x\" onerror=\"window.avRan='i'\">\n\nAfter."
    )
    _refresh(repo)
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    part = f"drawer-{view['short']}-description"
    wait_for(lambda: "Before." in _text(page, part), "the description to load")
    shown = _text(page, part)
    assert "Before." in shown and "After." in shown
    # The markup never lands, so it never runs: no element of it, and its flag stayed unset.
    assert not _js(page, f"!!document.querySelector('#{part} script, #{part} img')")
    assert not _js(page, "window.avRan !== undefined")


def test_the_ticket_renders_and_opens_as_a_doc(board_at):
    page, seed = board_at()
    ticketed = next(view for view in _tasks() if view["ticket"])
    # The fixture's ticket file predates the run; give it a heading the render shows.
    (seed.repos[0].project / "tickets" / "seed-demo.md").write_text(
        '---\nid: "seed-demo"\n---\n\n# The seeded ticket\n\nIts body.\n'
    )
    page("click", f"#card-{ticketed['short']}")
    root = _drawer(page, ticketed)
    ticket = f"{root}-ticket"
    wait_for(lambda: "The seeded ticket" in _text(page, ticket), "the ticket to render")
    assert _js(page, f"!!document.querySelector('#{ticket} h1')")
    board_tab = _js(page, "location.href")
    count = len(_tabs(page))
    page("click", f"#{ticket} button")
    wait_for(lambda: len(_tabs(page)) == count + 1, "a doc tab to open")
    [doc_tab] = [tab for tab in _tabs(page) if tab["url"] != board_tab and "/p/" in tab["url"]]
    page("tab", "close", doc_tab["tabId"])


def test_esc_closes_and_arrows_move(board_at):
    page, _seed = board_at("state=todo")
    tasks = [view for view in _tasks() if view["column"] == "todo"]
    first, second = tasks[0], tasks[1]
    page("click", f"#card-{first['short']}")
    root = _drawer(page, first)
    page("press", "Escape")
    wait_for(lambda: not _there(page, root), "the drawer to close")
    assert f"task={first['uid']}" not in _fragment(page)
    page("click", f"#card-{first['short']}")
    _drawer(page, first)
    page("press", "ArrowDown")
    _drawer(page, second)
    assert _state(page, "state.drawer?.uid") == second["uid"]


def test_the_drawer_follows_a_live_change(board_at):
    page, seed = board_at()
    page("set", "viewport", "900", "420")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    # Read the history part at the top of the scrolled column: a page that keeps its scroll keeps
    # what was read where it was (the browser anchors the scroll as the view's words change).
    at = _js(
        page,
        f"document.getElementById({root + '-history'!r}).scrollIntoView();"
        f"document.getElementById({root + '-history'!r}).getBoundingClientRect().top",
    )
    assert _js(page, "document.querySelector('.board-drawer').scrollTop") > 0
    bead = seed.task("ready")
    title = "The ready task, retitled while its drawer was open"
    seed.repos[0].tracker.bd.beads[bead]["title"] = title
    _refresh(seed.repos[0])
    wait_for(lambda: title in _text(page, f"{root}-head"), "the head to follow the change")
    moved = _js(page, f"document.getElementById({root + '-history'!r}).getBoundingClientRect().top")
    assert moved == pytest.approx(at, abs=4)


@pytest.fixture()
def held_task_json():
    """Hold task.json answers until released; `release()` lets the detail through."""
    release = threading.Event()
    answer = shell._BOARD_GETS["task.json"]

    def slow(handler, signed, row, rest):
        release.wait(30)
        answer(handler, signed, row, rest)

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._BOARD_GETS["task.json"] = slow
    try:
        yield release.set
    finally:
        shell._BOARD_GETS["task.json"] = answer


def test_a_failed_detail_offers_retry(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    # A straight swap, not monkeypatch: its undo would also undo the seeded fixtures' own patches.
    answer = shell._BOARD_GETS["task.json"]
    try:
        shell._BOARD_GETS["task.json"] = _reject
        page("click", f"#card-{view['short']}")
        root = _drawer(page, view)
        part = f"{root}-description"
        wait_for(lambda: "could not" in _text(page, part), "the failure to show")
        retry = f"#{part} button"
        assert _js(page, f"!!document.querySelector({retry!r})")
        # The fields part still shows what the board view knows.
        assert "Repo" in _text(page, f"{root}-fields")
    finally:
        shell._BOARD_GETS["task.json"] = answer
    page("click", retry)
    wait_for(
        lambda: "could not" not in _text(page, part) and "No history" in _text(page, f"{root}-history"),
        "the retry to load the detail",
    )


def _reject(handler, _signed, _row, _rest):
    handler._reject(500, "the test holds the detail")


def test_the_close_button_closes_the_drawer(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    page("click", f"#{root}-close")
    wait_for(lambda: not _there(page, root), "the drawer to close")
    assert f"task={view['uid']}" not in _fragment(page)


def test_focus_enters_the_drawer_and_returns_to_the_card(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    page("click", f"#{card}")
    root = _drawer(page, view)
    wait_for(
        lambda: _js(page, f"document.getElementById({root!r}).contains(document.activeElement)"),
        "focus to enter the drawer",
    )
    page("press", "Escape")
    wait_for(
        lambda: _js(page, f"document.activeElement?.id === {card!r}"),
        "focus to return to the card",
    )
    # The focus is the card's; the selection went with the drawer.
    assert _state(page, "state.selected") is None


def test_the_board_stays_usable_beside_the_drawer(board_at):
    page, seed = board_at()
    first, second = _view(seed, "ready"), _view(seed, "working")
    page("click", f"#card-{first['short']}")
    _drawer(page, first)
    page("click", f"#card-{second['short']}")
    _drawer(page, second)
    assert _state(page, "state.drawer?.uid") == second["uid"]
    assert _state(page, "state.selected") == second["uid"]


def test_the_id_copies_in_full(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    _js(
        page,
        "window.avCopied=null;"
        "Object.defineProperty(navigator.clipboard,'writeText',"
        "{value:(t)=>{window.avCopied=t;return Promise.resolve();}})",
    )
    page("click", f"#{root}-head .drawer-mini")
    wait_for(lambda: _js(page, "window.avCopied") == view["id"], "the full id to copy")
    assert "Copied" in _text(page, f"{root}-head")


def test_the_drawer_shows_what_it_has_while_loading(board_at, held_task_json):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    assert view["title"] in _text(page, f"{root}-head")
    assert "Repo" in _text(page, f"{root}-fields")
    assert re.search(r"loading", _text(page, f"{root}-description"), re.I)
    held_task_json()
    wait_for(lambda: "No history" in _text(page, f"{root}-history"), "the detail to land")


def test_empty_parts_say_so_or_are_left_out(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(
        lambda: "No description" in _text(page, f"{root}-description"),
        "the empty description to say so",
    )
    assert not _there(page, f"{root}-ticket")
    assert re.search(r"none|no history|empty", _text(page, f"{root}-history"), re.I)


def test_an_unknown_task_says_so(board_at):
    page, _seed = board_at("task=north/no-such-task")
    slug = "no-such-task"
    wait_for(lambda: "not on" in _text(page, f"drawer-{slug}"), "the unknown-task notice")
    page("click", f"#drawer-{slug}-close")
    wait_for(lambda: not _there(page, f"drawer-{slug}"), "the drawer to close")
    assert "task=north/no-such-task" not in _fragment(page)


def test_a_removed_task_says_why_its_drawer_closed(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    repo = _repo(seed, view)
    del repo.tracker.bd.beads[seed.task("ready")]
    _refresh(repo)
    wait_for(lambda: not _there(page, root), "the drawer to close")
    wait_for(lambda: _text(page, "toasts"), "the removal notice to show")
    notice = _text(page, "toasts")
    assert view["title"] in notice or view["id"] in notice


def test_arrows_stop_at_the_ends(board_at):
    page, _seed = board_at("state=todo")
    # The column's order: its ready cards, then the waiting ones.
    tasks = sorted((view for view in _tasks() if view["column"] == "todo"), key=lambda view: view["state"] == "waiting")
    first, last = tasks[0], tasks[-1]
    page("click", f"#card-{first['short']}")
    _drawer(page, first)
    page("press", "ArrowUp")
    settled(page)
    assert _state(page, "state.drawer?.uid") == first["uid"]
    page("scrollintoview", f"#card-{last['short']}")
    page("click", f"#card-{last['short']}")
    _drawer(page, last)
    page("press", "ArrowDown")
    settled(page)
    assert _state(page, "state.drawer?.uid") == last["uid"]


def test_the_next_task_starts_at_the_top(board_at):
    page, _seed = board_at("state=working")
    page("set", "viewport", "900", "420")
    tasks = [view for view in _tasks() if view["column"] == "working"]
    first, second = tasks[0], tasks[1]
    page("click", f"#card-{first['short']}")
    root = _drawer(page, first)
    _js(page, "document.querySelector('.board-drawer').scrollTop = 99999")
    assert _js(page, "document.querySelector('.board-drawer').scrollTop") > 0
    page("press", "ArrowDown")
    root = _drawer(page, second)
    wait_for(lambda: second["title"] in _text(page, f"{root}-head"), "the next task to open")
    assert _js(page, "document.querySelector('.board-drawer').scrollTop") == 0


def test_a_link_opens_a_new_tab(board_at):
    page, seed = board_at()
    repo = seed.repos[0]
    bead = seed.task("ready")
    here = f"http://{core.HOST}:{core.api_port()}/health"
    repo.tracker.bd.beads[bead]["description"] = f"See [the health page]({here})."
    _refresh(repo)
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(
        lambda: _js(page, f"!!document.querySelector('#{root}-description a')"),
        "the link to render",
    )
    board_tab = _js(page, "location.href")
    count = len(_tabs(page))
    page("click", f"#{root}-description a")
    wait_for(lambda: len(_tabs(page)) == count + 1, "the link's tab to open")
    [tab] = [tab for tab in _tabs(page) if tab["url"].rstrip("/") == here]
    page("tab", "close", tab["tabId"])
    assert _js(page, "location.href") == board_tab


def test_a_prerequisite_in_fields_opens_its_task(board_at):
    page, seed = board_at()
    waiting, ready = _view(seed, "waiting"), _view(seed, "ready")
    page("click", f"#card-{waiting['short']}")
    root = _drawer(page, waiting)
    wait_for(
        lambda: _js(page, f"!!document.querySelector('#{root}-fields [data-uid=\"{ready['uid']}\"]')"),
        "the prerequisite to be listed",
    )
    page("click", f'#{root}-fields [data-uid="{ready["uid"]}"]')
    _drawer(page, ready)
    assert _state(page, "state.drawer?.uid") == ready["uid"]


def test_a_refused_open_as_doc_says_why(board_at):
    page, _seed = board_at()
    ticketed = next(view for view in _tasks() if view["ticket"])

    def refuse(_row, _body):
        raise core.Refused("the test refuses the doc")

    # A straight swap, as task.json's is: the shared monkeypatch's undo would undo the seed's own.
    answer = board_api.POSTS["/ticket"]
    try:
        board_api.POSTS["/ticket"] = refuse
        page("click", f"#card-{ticketed['short']}")
        root = _drawer(page, ticketed)
        ticket = f"{root}-ticket"
        wait_for(lambda: "Open as doc" in _text(page, ticket), "the ticket part")
        count = len(_tabs(page))
        page("click", f"#{ticket} button")
        wait_for(lambda: "refuses the doc" in _text(page, ticket), "the refusal to show in the part")
        assert len(_tabs(page)) == count
    finally:
        board_api.POSTS["/ticket"] = answer


def test_arrows_do_nothing_on_a_task_outside_the_order(board_at, seeded):
    seeded()
    epic = next((view for view in _tasks() if view["is_epic"]), None)
    assert epic is not None, "the seed keeps an epic for the off-order check"
    page, _seed = board_at(f"group=epic&task={epic['uid']}")
    root = _drawer(page, epic)
    assert _there(page, f"{root}-head")
    page("press", "ArrowDown")
    page("press", "ArrowUp")
    settled(page)
    assert _state(page, "state.drawer?.uid") == epic["uid"]


def test_a_task_with_no_card_is_not_called_removed(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)

    # The List draws a row for the task, not a card. Back and Forward each apply the address's
    # whole state in one step, so a close that lands with the view's change is no removal.
    page("click", "#view-switch-list")
    wait_for(lambda: "view=list" in _fragment(page), "the List to show")
    page("press", "Escape")
    wait_for(lambda: not _there(page, root), "the drawer to close")
    page("back")
    _drawer(page, view)
    page("forward")
    wait_for(lambda: not _there(page, root), "the drawer to close with the view")
    settled(page)
    assert "removed" not in _text(page, "toasts")

    # A folded column draws no card for its task: the Done column folds what closed over a week
    # ago. Opening it from the address and closing is no removal either.
    repo = seed.repos[1]
    bead = seed.task("done", 1)
    repo.tracker.bd.beads[bead]["closed_at"] = "2020-01-01T00:00:00Z"
    _refresh(repo)
    page("click", "#view-switch-board")
    done = _view(seed, "done", 1)
    _dispatch(page, {"type": "openDrawer", "uid": done["uid"]})
    folded = _drawer(page, done)
    assert not _there(page, f"card-{done['short']}"), "the done task's card is folded away"
    page("press", "Escape")
    wait_for(lambda: not _there(page, folded), "the folded task's drawer to close")
    settled(page)
    assert "removed" not in _text(page, "toasts")

    # Nor is a filter that hides it a removal: Back applies the filter and the close in one step.
    _dispatch(page, {"type": "openDrawer", "uid": view["uid"]})
    _drawer(page, view)
    page("press", "Escape")
    wait_for(lambda: not _there(page, root), "the drawer to close")
    _dispatch(page, {"type": "setFilter", "field": "state", "value": "done"})
    wait_for(lambda: "state=done" in _fragment(page), "the filter to reach the address")
    page("forward")
    _drawer(page, view)
    page("back")
    wait_for(lambda: not _there(page, root), "the filter and the close to land together")
    settled(page)
    assert "removed" not in _text(page, "toasts")


def test_the_open_drawer_follows_a_live_change(board_at):
    page, seed = board_at()
    page("set", "viewport", "900", "420")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(lambda: "No history" in _text(page, f"{root}-history"), "the detail to land")
    repo = seed.repos[0]
    bead = seed.task("ready")
    repo.tracker.bd.beads[bead]["description"] = "A description the live change brings."
    # The status change is what the event stream carries; the refetch it causes brings the
    # description and the history the change left.
    _js(page, "document.querySelector('.board-drawer').scrollTop = 99999")
    down = _js(page, "document.querySelector('.board-drawer').scrollTop")
    assert down > 0, "the drawer scrolled before the live change"
    assert repo.tracker.bd.run(["bd", "update", bead, "--status", "in_progress"]) == 0
    _refresh(repo)
    wait_for(
        lambda: "live change" in _text(page, f"{root}-description"),
        "the description to follow the live change",
    )
    assert "in_progress" in _text(page, f"{root}-history")
    # The reading place was not lost to the new answer: the old detail stayed while it fetched, so
    # the scroll never snapped back to the top.
    assert _js(page, "document.querySelector('.board-drawer').scrollTop") > 0


def test_drawer_edit_fields_roundtrip(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(lambda: _there(page, f"{root}-edit"), "the edit form")
    repo = _repo(seed, view)
    bead = view["id"]

    page("fill", f"#{root}-edit-title", "A corrected title")
    page("fill", f"#{root}-edit-details", "Corrected details.")
    page("select", f"#{root}-edit-priority", "1")
    page("click", f"#{root}-edit-save")
    wait_for(lambda: "Saved" in _text(page, f"{root}-edit-said"), "the save to answer")

    held = repo.tracker.bd.beads[bead]
    assert held["title"] == "A corrected title"
    assert held["description"] == "Corrected details."
    assert held["priority"] == 1
    # The board redraws from the service's shape, not from what the form typed.
    _refresh(repo)
    wait_for(lambda: "A corrected title" in _text(page, f"{root}-head"), "the drawer to show the saved title")
    wait_for(lambda: _view_of(bead)["title"] == "A corrected title", "the board's view to carry the title")


def test_dep_editor_refusal_shown(board_at):
    page, seed = board_at()
    ready, waiting = _view(seed, "ready"), _view(seed, "waiting")
    page("click", f"#card-{ready['short']}")
    root = _drawer(page, ready)
    wait_for(lambda: _there(page, f"{root}-deps"), "the dependency editor")
    repo = _repo(seed, ready)
    before = [d for d in repo.tracker.bd.beads[ready["id"]]["dependencies"] if d["type"] == "blocks"]

    page("fill", f"#{root}-dep-other", waiting["id"])
    page("click", f"#{root}-dep-add")
    wait_for(lambda: "cycle" in _text(page, f"{root}-deps-said").lower(), "bd's refusal to show in the editor")

    after = [d for d in repo.tracker.bd.beads[ready["id"]]["dependencies"] if d["type"] == "blocks"]
    assert after == before, "a refused dependency wrote nothing"


def test_bulk_start_per_item_answers(board_at):
    page, seed = board_at(tasks=10, repos=1)
    _owner()
    ready = [view for view in _tasks() if view["state"] == "ready"]
    assert len(ready) == 10
    for view in ready:
        page("click", f"#card-{view['short']} input.card-bulk")
    wait_for(lambda: _js(page, "window.__board.getState().bulk.length") == 10, "ten tasks checked")

    # One task closes behind the page's back: its Start is refused while the others run.
    refused = ready[0]
    repo = seed.repos[0]
    assert repo.tracker.bd.run(["bd", "close", refused["id"], "--reason", "done elsewhere"]) == 0
    _refresh(repo)
    page("click", "#bulk-start")
    wait_for(
        lambda: _js(page, "document.querySelectorAll('#bulk-answers li').length") == 10,
        "one answer for each checked task",
        seconds=120,
    )
    answers = _js(
        page,
        "[...document.querySelectorAll('#bulk-answers li')].map((li) => ({ok: li.dataset.ok, text: li.innerText}))",
    )
    assert [answer["ok"] for answer in answers].count("true") == 9
    [bad] = [answer for answer in answers if answer["ok"] == "false"]
    assert refused["id"] in bad["text"] and "Done" in bad["text"]
    # Every task that started left Ready; the refused one stayed Done.
    wait_for(
        lambda: sum(_view_of(view["id"])["state"] != "ready" for view in ready[1:]) == 9,
        "the board to show the nine starts",
        seconds=120,
    )
    assert _view_of(refused["id"])["state"] == "done"


def test_the_chip_reads_and_close_is_large_enough(board_at, held_task_json):
    page, seed = board_at()
    # While the detail is held, the loading lines say they are a status.
    ticketed = next(view for view in _tasks() if view["ticket"])
    _dispatch(page, {"type": "openDrawer", "uid": ticketed["uid"]})
    root = _drawer(page, ticketed)
    assert _js(page, f"document.getElementById({root!r}).querySelectorAll('p[role=status]').length") == 3, (
        "the description, ticket and history loading lines are status lines"
    )
    held_task_json()
    wait_for(lambda: _state(page, "state.detail !== null"), "the detail to land")

    # Every state's label reads at 4.5:1 against the page's ground, in each theme.
    states = [
        *(_view(seed, name, 0) for name in ("ready", "waiting", "held", "working", "needs_you", "starting")),
        *(_view(seed, name, 1) for name in ("done", "cancelled", "failed", "stopped", "in_review")),
    ]
    for media in ("dark", "light"):
        page("set", "media", media)
        for view in states:
            _dispatch(page, {"type": "openDrawer", "uid": view["uid"]})
            _drawer(page, view)
            fg, bg = _ground(page, f"#drawer-{view['short']}-head .drawer-chip")
            ratio = _contrast(fg, bg)
            assert ratio >= 4.5, f"{view['state']}'s chip label is {ratio:.2f}:1 in {media}"

    # Close is a full touch target on a phone.
    page("set", "viewport", "375", "700")
    view = _view(seed, "ready")
    _dispatch(page, {"type": "openDrawer", "uid": view["uid"]})
    root = _drawer(page, view)
    size = _js(
        page, f"(r => [r.width, r.height])(document.getElementById({root + '-close'!r}).getBoundingClientRect())"
    )
    assert size[0] >= 44 and size[1] >= 44, f"Close is {size[0]}x{size[1]}px at 375px"

    # A reload with the drawer open puts focus inside it again.
    page("reload")
    wait_for(lambda: _js(page, "!!window.__board"), "the board to load")
    wait_for(
        lambda: _js(page, f"document.getElementById({root!r})?.contains(document.activeElement)"),
        "focus inside the drawer",
    )


def test_the_seed_holds_the_tasks_these_checks_need(seeded):
    seeded()
    tasks = _tasks()
    todos = [view for view in tasks if view["column"] == "todo"]
    assert len(todos) >= 2, "the arrows need two tasks in the view's order"
    working = [view for view in tasks if view["column"] == "working"]
    assert len(working) >= 2, "the next-task scroll check needs two working tasks"
    assert any(view["ticket"] for view in tasks), "the ticket checks need a ticketed task"
    assert any(view["is_epic"] for view in tasks), "the off-order check needs an epic"


def test_an_older_detail_cannot_replace_the_new_description(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    # Hold the first decoded response, not the connection: Chrome can serialize identical GETs.
    _js(
        page,
        """(() => {
        const json = Response.prototype.json;
        Response.prototype.json = async function () {
            const data = await json.call(this);
            if (this.url.includes('/task.json?') && !window.releaseDetail) {
                await new Promise(resolve => { window.releaseDetail = resolve; });
            }
            return data;
        };
    })()""",
    )
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    wait_for(lambda: _js(page, "!!window.releaseDetail"), "the first detail to arrive")
    repo = seed.repos[0]
    repo.tracker.bd.beads[view["id"]].update(description="Revised description")
    assert repo.tracker.bd.run(["bd", "update", view["id"], "--status", "in_progress"]) == 0
    _refresh(repo)
    part = f"{root}-description"
    wait_for(lambda: "Revised description" in _text(page, part), "the newer answer to arrive")
    _js(page, "window.releaseDetail(); new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert "Revised description" in _text(page, part)
