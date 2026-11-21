"""Browser tests for the board's task drawer (the ``board`` fixture from ``conftest``).

The drawer shows one task beside the board: the board keeps its filter, its scroll and its
selection, so the view's ids stay stable between checks (each test holds its own browser).
"""

import re
import threading

import pytest
from avlib import board, core, views
from avlib.routes import board_api, board_events, board_repos, shell
from browser_support import wait_for


def _js(page, script):
    """``script``'s value in the page."""
    return page("eval", script)["result"]


def _there(page, element_id):
    return _js(page, f"document.getElementById({element_id!r}) !== null")


def _text(page, element_id):
    return _js(page, f"document.getElementById({element_id!r})?.innerText ?? ''")


def _state(page, read):
    """A value of the store's state, through the hook the `test` address asked for."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _fragment(page):
    return _js(page, "location.hash")


def _tasks():
    return views.snapshot(board_repos.gather())["tasks"]


def _view(seed, state, repo=0):
    """The seeded repo's task in `state` among the fetched views."""
    bead = seed.task(state, repo)
    return next(view for view in _tasks() if view["id"] == bead)


def _repo(seed, view):
    """The repo whose bead prefix `view`'s task id carries."""
    return next(repo for repo in seed.repos if view["id"].startswith(f"{repo.name}-"))


def _drawer(page, view):
    """Wait for the task's drawer and hand back its part prefix."""
    root = f"drawer-{view['short']}"
    wait_for(lambda: _there(page, root), f"the {root} drawer to open")
    return root


def _refresh(repo):
    board.refresh(repo.project)
    board_events.watched(repo.project)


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
        "Before.\n\n<script>window.avRan='s'</script>"
        '<img src="x" onerror="window.avRan=\'i\'">\n\nAfter.'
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
        page, f"document.getElementById({root + '-history'!r}).scrollIntoView();"
        f"document.getElementById({root + '-history'!r}).getBoundingClientRect().top"
    )
    assert _js(page, "document.querySelector('.board-drawer').scrollTop") > 0
    bead = seed.task("ready")
    title = "The ready task, retitled while its drawer was open"
    seed.repos[0].tracker.bd.beads[bead]["title"] = title
    _refresh(seed.repos[0])
    wait_for(
        lambda: title in _text(page, f"{root}-head"), "the head to follow the change"
    )
    moved = _js(page, f"document.getElementById({root + '-history'!r}).getBoundingClientRect().top")
    assert moved == pytest.approx(at, abs=4)


def test_the_drawer_is_full_width_on_a_phone(board_at):
    page, seed = board_at()
    page("set", "viewport", "375", "700")
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    # The shell keeps its folded panel rail, so the drawer's "full width" is the board's whole row:
    # it covers the view beside it, well past the 40% a wide window gives it.
    width = _js(page, f"document.getElementById({root!r}).getBoundingClientRect().width")
    board = _js(page, "document.querySelector('.board-main').getBoundingClientRect().width")
    assert width == pytest.approx(board, abs=2) and width > 375 * 0.4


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
    assert _state(page, "state.selected") == view["uid"]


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


def _beat(page):
    """Let a press that should do nothing land: a wrong move has this long to appear."""
    wait_for(lambda: False, "a beat", seconds=0.5, fail=False)


def test_arrows_stop_at_the_ends(board_at):
    page, _seed = board_at("state=todo")
    tasks = [view for view in _tasks() if view["column"] == "todo"]
    first, last = tasks[0], tasks[-1]
    page("click", f"#card-{first['short']}")
    _drawer(page, first)
    page("press", "ArrowUp")
    _beat(page)
    assert _state(page, "state.drawer?.uid") == first["uid"]
    page("click", f"#card-{last['short']}")
    _drawer(page, last)
    page("press", "ArrowDown")
    _beat(page)
    assert _state(page, "state.drawer?.uid") == last["uid"]


def test_arrows_in_a_text_field_move_no_task(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    page("click", f"#card-{view['short']}")
    root = _drawer(page, view)
    page("focus", f"#{root}-reply textarea")
    page("press", "ArrowDown")
    page("press", "j")
    _beat(page)
    assert _state(page, "state.drawer?.uid") == view["uid"]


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
    wait_for(
        lambda: second["title"] in _text(page, f"{root}-head"), "the next task to open"
    )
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
        lambda: _js(
            page, f"!!document.querySelector('#{root}-fields [data-uid=\"{ready['uid']}\"]')"
        ),
        "the prerequisite to be listed",
    )
    page("click", f"#{root}-fields [data-uid=\"{ready['uid']}\"]")
    _drawer(page, ready)
    assert _state(page, "state.drawer?.uid") == ready["uid"]


def test_a_refused_open_as_doc_says_why(board_at):
    page, _seed = board_at()
    ticketed = next(view for view in _tasks() if view["ticket"])

    def refuse(_row, _body):
        raise ValueError("the test refuses the doc")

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
        wait_for(
            lambda: "refuses the doc" in _text(page, ticket), "the refusal to show in the part"
        )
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
    _beat(page)
    assert _state(page, "state.drawer?.uid") == epic["uid"]


def test_the_seed_holds_the_tasks_these_checks_need(seeded):
    seeded()
    tasks = _tasks()
    todos = [view for view in tasks if view["column"] == "todo"]
    assert len(todos) >= 2, "the arrows need two tasks in the view's order"
    working = [view for view in tasks if view["column"] == "working"]
    assert len(working) >= 2, "the next-task scroll check needs two working tasks"
    assert any(view["ticket"] for view in tasks), "the ticket checks need a ticketed task"
    assert any(view["is_epic"] for view in tasks), "the off-order check needs an epic"


def test_reviewer_activity_names_its_author_in_the_drawer(board_at):
    page, seed = board_at()
    view = _view(seed, "in_review")
    page("click", f"#card-{view['short']}")
    part = _drawer(page, view) + "-activity"
    project = str(_repo(seed, view).project)
    entry = {"kind": "said", "text": "Checked the change", "at": "2026-11-16T12:00:00Z"}
    board_events.activity(project, view["id"], {**entry, "id": "author-line"})
    board_events.activity(project, view["id"] + ":review", {**entry, "id": "review-line"})
    wait_for(lambda: _text(page, part).count(entry["text"]) == 2, "both agents' entries to arrive")
    lines = _js(page, f"Array.from(document.querySelectorAll('#{part} li'), row => row.textContent)")
    assert entry["text"] in lines and "Reviewer: Checked the change" in lines
