"""The Board view's columns, cards, lanes, summary, selection and quick-add in a real Chrome driven
by agent-browser: each check of the ticket's acceptance table on the seeded board. A starting state
is reached through the address or an id of the frame, never through a control another ticket draws.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
import re
import threading
from datetime import timedelta

import board_seed
import pytest
from avlib import act, board, views
from avlib.board import joined
from avlib.routes import board_stream, shell
from browser_support import wait_for
from fake_bd import answer_writes


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])

# The board's columns: each view's `column` value and the element id of the column that holds it.
COLUMNS = views.rules()["columns"]
COL_ID = {
    "todo": "col-todo",
    "working": "col-working",
    "needs_you": "col-needs-you",
    "in_review": "col-in-review",
    "done": "col-done",
}
HEADS = [f"{col}-head" for col in COL_ID.values()]


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(joined.gather())["tasks"]


def _view(seed, state: str, repo: int = 0) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state, repo)
    return next(view for view in _tasks() if view["id"] == bead)


def _epics() -> list[dict]:
    """The epic entries the board's API answers now."""
    return views.snapshot(joined.gather())["epics"]


def _lane(entry: dict) -> str:
    """The element id of an epic's lane: it is built from the short of the epic's own bead, the first
    of the entry's uids, which names one task on the board whatever the epic's title is."""
    [short] = [view["short"] for view in _tasks() if view["uid"] == entry["uids"][0]]
    return f"lane-{short}"


def _stamp_close(seed, repo: int, bead: str, days: float) -> None:
    """Move a closed bead's close to `days` before the time the page reads."""
    seed.repos[repo].tracker.bd.beads[bead]["closed_at"] = (board_seed.NOW - timedelta(days=days)).isoformat()
    board.refresh(seed.repos[repo].project)  # as a watcher process leaves it
    board_stream.watched(seed.repos[repo].project)  # and the server's watch sees the snapshot move


def _close_ago(seed, repo: int, title: str, days: float) -> str:
    """A closed bead in the repo's tracker, its close stamped `days` before now."""
    bd = seed.repos[repo].tracker.bd
    bead = bd.create(title)
    assert bd.run(["bd", "close", bead, "--reason", "closed for the test"]) == 0
    _stamp_close(seed, repo, bead, days)
    return bead


def _card_in(page, card: str, column: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(card)})?.closest('.col')?.dataset.col") == column


def _card_column(page, view: dict, unfolded: bool = True) -> bool:
    """Whether the task's card sits in its column. Done is folded by default: only while `unfolded`
    does a close inside the week draw a card, and an older close never does."""
    if view["column"] == "done" and (not unfolded or not board_seed.recent(view)):
        return not _in_page(page, f"card-{view['short']}")
    return _card_in(page, f"card-{view['short']}", view["column"])


def test_five_columns_of_minimal_cards(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board to load")
    page("click", "#col-done-fold")
    wait_for(
        lambda: not _js(page, "document.getElementById('col-done').classList.contains('folded')"), "Done to unfold"
    )
    heads = _js(page, "[...document.querySelectorAll('.col-head')].map((el) => el.id)")
    assert heads == HEADS
    assert _js(page, "[...document.querySelectorAll('.col')].map((el) => el.id)") == [*COL_ID.values()]
    for view in _tasks():
        card = f"card-{view['short']}"
        assert _card_column(page, view), view["id"]
        if view["column"] == "done" and not board_seed.recent(view):
            continue
        # The title on top, the id first of the marks under it.
        title = _js(page, f"document.querySelector('#{card} .card-title').textContent")
        mark = _js(page, f"document.querySelector('#{card} .card-meta .card-id').textContent")
        assert (title, mark) == (view["title"], view["id"])


def test_ready_working_and_done_have_different_colours(board_at):
    page, seed = board_at()
    bead = _close_ago(seed, 1, "Done for the colours", 1)
    wait_for(lambda: _in_page(page, "col-todo"), "the board to load")
    page("click", "#col-done-fold")
    done = next(v for v in _tasks() if v["id"] == bead)
    wait_for(lambda: _in_page(page, f"card-{done['short']}"), "Done's cards")
    marks = {}
    for view in (_view(seed, "ready"), _view(seed, "working"), done):
        mark = _js(page, f"getComputedStyle(document.querySelector('#card-{view['short']} .card-dot')).backgroundColor")
        marks[view["state"]] = mark
    assert len(set(marks.values())) == 3, marks


def test_epic_lanes_show_progress(board_at):
    page, seed = board_at("group=epic")
    tasks = _tasks()
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes to draw")
    lanes = _js(page, "[...document.querySelectorAll('.lane')].map((el) => el.id)")
    epics = _epics()
    assert lanes == [*(_lane(entry) for entry in epics), "lane-none"]
    for entry in epics:
        lane = _lane(entry)
        children = [v for v in tasks if v["epic"] == entry["key"] and not v["is_epic"]]
        done = sum(v["column"] == "done" for v in children)
        head = _js(page, f"document.getElementById('{lane}-head')?.textContent ?? ''")
        assert entry["title"] in head and f"{done}/{len(children)}" in head, (entry["key"], head)
        width = _js(page, f"document.querySelector('#{lane}-progress i')?.style.width")
        assert width is not None and abs(float(width[:-1]) - 100 * done / len(children)) < 0.01, width
        assert all(_card_column(page, view, unfolded=False) for view in children)
    loose = [v for v in tasks if not v["epic"] and not v["is_epic"]]
    assert loose
    for view in loose:
        if view["column"] == "done":
            # Done stays folded in the lanes: no card, recent or not.
            assert not _in_page(page, f"card-{view['short']}"), view["id"]
            continue
        found = _js(page, f"document.getElementById('card-{view['short']}')?.closest('.lane')?.id")
        assert found == "lane-none", (view["id"], found)


def test_hover_shows_the_summary_and_primary_action(board_at, seeded):
    seed = seeded()
    bd = seed.repos[0].tracker.bd
    bead = bd.create("Summarise the hover", description="The first line.\nA second line.\n")
    board.refresh(seed.repos[0].project)
    page, _ = board_at()
    view = next(v for v in _tasks() if v["id"] == bead)
    assert view["primary"] == "start"
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("hover", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary to open")
    assert "The first line." in _js(page, f"document.getElementById({json.dumps(summary)}).textContent")
    assert _in_page(page, f"card-{view['short']}-action-start")


def test_selection_highlights_prerequisites_and_dependents(board_at, seeded):
    seed = seeded()
    south = seed.repos[1]
    [dependent] = [b["id"] for b in south.tracker.bd.beads.values() if b["title"] == "Backfill the seed's notes"]
    extra = south.tracker.bd.create("Read the backfilled notes")
    south.tracker.bd.block(extra, dependent)
    board.refresh(south.project)
    page, _ = board_at()
    tasks = _tasks()
    view = next(v for v in tasks if v["id"] == dependent)
    done, added = _view(seed, "done", repo=1), next(v for v in tasks if v["id"] == extra)
    other = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")

    # A waiting card sorts after the ready ones, below the column's fold.
    page("scrollintoview", f"#{card}")
    page("click", f"#{card}")
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    assert _state(page, "state.selected") == view["uid"]
    assert _js(page, f"document.getElementById('card-{done['short']}-relation')?.textContent") == "needs"
    assert _js(page, f"document.getElementById('card-{added['short']}-relation')?.textContent") == "needed by"
    assert "selected" in _js(page, f"document.getElementById({json.dumps(card)}).className")
    assert "dim" in _js(page, f"document.getElementById('card-{other['short']}').className")
    bar = _js(page, "document.getElementById('selection-bar').textContent")
    assert "1 prerequisite" in bar and "1 dependent" in bar and view["id"] in bar, bar

    page("click", "#selection-bar-clear")
    wait_for(lambda: _state(page, "state.selected") is None, "the selection to clear")
    assert _js(page, f"document.getElementById('card-{done['short']}-relation')?.textContent ?? ''") == ""
    assert "dim" not in _js(page, f"document.getElementById('card-{other['short']}').className")
    # The drawer the click opened stays open.
    assert _state(page, "state.drawer?.uid") == view["uid"]


def test_done_unfolds_to_the_last_seven_days(board_at, seeded):
    seed = seeded()
    recent = _close_ago(seed, 0, "Closed two days ago", 2)
    older = _close_ago(seed, 0, "Closed ten days ago", 10)
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-done"), "the board")
    tasks = _tasks()
    recent_view, older_view = (next(v for v in tasks if v["id"] == bead) for bead in (recent, older))
    # Folded by default: no card, recent or not.
    assert not _in_page(page, f"card-{recent_view['short']}")
    assert not _in_page(page, f"card-{older_view['short']}")
    page("click", "#col-done-fold")
    wait_for(lambda: _in_page(page, f"card-{recent_view['short']}"), "the recent done card")
    assert not _in_page(page, f"card-{older_view['short']}")
    left = sum(v["column"] == "done" and not board_seed.recent(v) for v in tasks)
    assert left and f"{left} older" in _js(page, "document.getElementById('col-done').textContent")


def test_quick_add_creates_a_task(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Write the report")
    page("press", "Enter")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'Write the report')",
    )
    wait_for(card, "the new card in To do")
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == ""
    assert _js(page, "document.activeElement?.id") == "col-todo-quickadd-input"


def test_a_refused_quick_add_keeps_the_text(board_at, seeded, monkeypatch):
    seeded()
    answer_writes(monkeypatch, lambda project, argv: (1, "the tracker refuses the create"))
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Never lands")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "col-todo-quickadd-error"), "the reason to show")
    assert "the tracker refuses the create" in _js(
        page, "document.getElementById('col-todo-quickadd-error').textContent"
    )
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == "Never lands"


def test_nothing_is_draggable(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    # red-first: exempt a preservation check — the stubs were no less draggable
    assert _js(page, "document.querySelectorAll('[draggable=\"true\"]').length") == 0
    assert not _js(page, "[...document.querySelectorAll('.card')].some((el) => el.draggable)")


def _open_tip(page, head: str, end: str = "") -> str:
    """Open a column's tip with the pointer on its head and answer the tip's id; the view is
    scrolled sideways to `end` (its start or its end) first when one is named. The head is no tab
    stop: a screen reader hears what the tip says as the head's description."""
    tip = f"{head.removesuffix('-head')}-tip"
    if end:
        left = "0" if end == "start" else "view.scrollWidth"
        _js(page, f"(() => {{ const view = document.querySelector('.board-view'); view.scrollLeft = {left}; return 1; }})()")
    page("hover", f"#{head}")
    wait_for(lambda: _in_page(page, tip), f"the tip of {head}")
    return tip


def _close_tip(page, tip: str) -> None:
    """Take the pointer and the focus off the head and wait for its tip to go."""
    page("mouse", "move", "1", "1")
    _js(page, "document.activeElement?.blur()")
    wait_for(lambda: not _in_page(page, tip), f"{tip} to close")


def test_each_column_explains_itself(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    says = {
        "col-todo": "Ready",
        "col-working": "Working",
        "col-needs-you": "Needs you",
        "col-in-review": "In review",
        "col-done": "Done",
    }
    for col, word in says.items():
        tip = _open_tip(page, f"{col}-head")
        said = _js(page, f"document.getElementById({json.dumps(tip)}).textContent")
        assert word in said, col
        assert _js(page, f"document.getElementById('{col}-head').getAttribute('aria-description')") == said, col
        _close_tip(page, tip)


def test_an_empty_board_keeps_its_columns(board_at):
    page, seed = board_at(repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "col-todo"), "the columns")
    for col in COL_ID.values():
        head = f"{col}-head"
        assert page("is", "visible", f"#{head}")["visible"], head
        assert "0" in _js(page, f"document.getElementById({json.dumps(head)}).textContent")
    assert page("is", "visible", "#col-todo-quickadd-input")["visible"]
    assert not _in_page(page, "board-no-match")
    assert not _in_page(page, "col-todo-quickadd-error")


def test_no_match_says_so_on_the_board(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    page("fill", "#filter-input", "no task anywhere says this")
    wait_for(lambda: _in_page(page, "board-no-match"), "the no-match line")
    text = _js(page, "document.getElementById('board-no-match').textContent.toLowerCase()")
    assert "no task matches the filter" in text


def test_a_long_column_is_virtualised(board_at):
    page, seed = board_at(repos=1, tasks=300)
    wait_for(lambda: _in_page(page, "card-1"), "the first card")
    drawn = _js(page, "document.querySelectorAll('[id^=\"card-\"]').length")
    assert 0 < drawn < 100, drawn
    # The column scrolls on its own at a desktop's width.
    _js(page, "const col = document.getElementById('col-todo'); col.scrollTop = col.scrollHeight; 'scrolled'")
    wait_for(lambda: _in_page(page, "card-300"), "the last card after the scroll")
    assert _js(page, "document.getElementById('card-300').checkVisibility()")


def test_a_long_id_is_cut_and_shown_in_full(board_at, seeded):
    seed = seeded()
    bd = seed.repos[0].tracker.bd
    bead = bd.create("A task with a long id")
    held = bd.beads.pop(bead)
    held["id"] = "north-a-bead-id-too-long-for-its-card-to-show-in-full"
    bd.beads[held["id"]] = held
    board.refresh(seed.repos[0].project)
    page, _ = board_at()
    view = next(v for v in _tasks() if v["id"] == held["id"])
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    code = f"document.querySelector('#{card} code')"
    assert _js(page, f"{code}.getAttribute('title')") == held["id"]
    assert _js(page, f"{code}.scrollWidth > {code}.clientWidth")
    assert _js(page, f"getComputedStyle({code}).textOverflow") == "ellipsis"
    page("hover", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary")
    assert held["id"] in _js(page, f"document.getElementById({json.dumps(summary)}).textContent")


def test_a_card_names_its_state_in_words(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    for state, repo in (("ready", 0), ("working", 0), ("needs_you", 0)):
        view = _view(seed, state, repo)
        name = _js(page, f"document.getElementById('card-{view['short']}').getAttribute('aria-label') ?? ''")
        assert view["id"] in name and view["title"] in name and view["label"] in name, (state, name)


def test_enter_on_a_focused_card_opens_it(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("focus", f"#{card}")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, f"drawer-{view['short']}"), "the drawer to open")
    assert _state(page, "state.drawer?.uid") == view["uid"]


def test_focus_shows_the_summary_and_reaches_its_button(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("focus", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary to open")
    page("press", "Tab")
    wait_for(
        lambda: _js(page, f"document.activeElement?.id === 'card-{view['short']}-action-start'"),
        "the focus to land on the summary's button",
    )


def test_the_summary_stays_open_under_the_pointer(board_at):
    page, seed = board_at()
    view = _view(seed, "needs_you")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("hover", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary to open")
    button = f"card-{view['short']}-action-answer"
    wait_for(lambda: _in_page(page, button), "the summary's button")
    box = page("get", "box", f"#{button}")
    target = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    here = page("get", "box", f"#{card}")
    start = (here["x"] + here["width"] / 2, here["y"] + here["height"] / 2)
    for step in (0.4, 0.7, 1.0):
        page(
            "mouse",
            "move",
            str(start[0] + (target[0] - start[0]) * step),
            str(start[1] + (target[1] - start[1]) * step),
        )
        assert _in_page(page, summary), "the summary closed under the pointer"
    page("click", f"#{button}")
    wait_for(lambda: _state(page, "state.drawer?.uid") == view["uid"], "the press to act")
    assert _state(page, "state.drawer?.part") == "permission"


def test_the_summary_says_state_agent_and_activity(board_at):
    page, seed = board_at()
    view = _view(seed, "working")
    assert view["agent"] and view["agent"]["label"]
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("hover", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary")
    text = _js(page, f"document.getElementById({json.dumps(summary)}).textContent")
    assert view["id"] in text and view["label"] in text and view["agent"]["label"] in text, text
    assert view["line"] and view["line"] in text, (view["line"], text)


def test_a_done_prerequisite_shows_while_done_is_folded(board_at):
    page, seed = board_at()
    south = seed.repos[1]
    [dependent] = [b["id"] for b in south.tracker.bd.beads.values() if b["title"] == "Backfill the seed's notes"]
    done = _view(seed, "done", repo=1)
    view = next(v for v in _tasks() if v["id"] == dependent)
    page("scrollintoview", f"#card-{view['short']}")
    page("click", f"#card-{view['short']}")
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection")
    # Done is folded, yet the selected task's done prerequisite shows, with its tag.
    assert _card_in(page, f"card-{done['short']}", "done")
    assert _js(page, f"document.getElementById('card-{done['short']}-relation')?.textContent") == "needs"


def test_a_click_opens_the_task_and_selects_it(board_at):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("click", f"#{card}")
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    assert _state(page, "state.selected") == view["uid"]
    assert _state(page, "state.drawer?.uid") == view["uid"]
    buttons = _js(page, "[...document.querySelectorAll('#selection-bar button')].map((el) => el.id)")
    assert buttons == ["selection-bar-clear"], buttons


def test_an_empty_quick_add_posts_nothing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    before, titles = creates(), [v["title"] for v in _tasks()]
    page("fill", "#col-todo-quickadd-input", "   ")
    page("press", "Enter")
    assert creates() == before
    assert [v["title"] for v in _tasks()] == titles
    assert not _in_page(page, "board-no-match")


def test_quick_add_waits_for_an_ime(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    page("fill", "#col-todo-quickadd-input", "half composed")
    _js(
        page,
        "document.getElementById('col-todo-quickadd-input').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true})); 'sent'",
    )
    assert creates() == 0
    assert not [v for v in _tasks() if v["title"] == "half composed"]
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == "half composed"


def test_quick_add_says_which_repo_it_adds_to(board_at, seeded):
    seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    assert "north" in page("get", "attr", "#col-todo-quickadd-input", "placeholder")["value"]
    page, _ = board_at("repo=south")
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add under the repo filter")
    assert "south" in page("get", "attr", "#col-todo-quickadd-input", "placeholder")["value"]
    page("fill", "#col-todo-quickadd-input", "South's new task")
    page("press", "Enter")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'South\\'s new task')",
    )
    wait_for(card, "the new card in To do")
    [made] = [v for v in _tasks() if v["title"] == "South's new task"]
    assert made["repo"] == "south"


def test_a_double_enter_creates_one_task(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Only once")
    _js(
        page,
        "const input = document.getElementById('col-todo-quickadd-input');"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 'sent'",
    )
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Only once"], "the task")
    assert len([v for v in _tasks() if v["title"] == "Only once"]) == 1
    assert len([argv for _, argv in seed.repos[0].tracker.calls if argv[:2] == ["bd", "create"]]) == 1


def test_a_lane_head_opens_the_epics_drawer(board_at):
    page, seed = board_at("group=epic")
    [entry] = _epics()
    lane = _lane(entry)
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head's button")
    assert not _in_page(page, "lane-none-open")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the epic's drawer")
    assert _state(page, "state.drawer?.uid") == entry["uids"][0]


def test_by_epic_keeps_the_columns_and_the_quick_add(board_at):
    """By epic, a board with no epic keeps its columns under the one row of heads, and no "No epic"
    heading names what no task has."""
    page, seed = board_at("group=epic", repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "lane-none-col-todo"), "the columns")
    assert not _in_page(page, "lane-none-head")
    for col in COL_ID.values():
        head = f"{col}-head"
        assert page("is", "visible", f"#{head}")["visible"], head
        assert "0" in _js(page, f"document.getElementById({json.dumps(head)}).textContent")
    assert page("is", "visible", "#col-todo-quickadd-input")["visible"]
    page("fill", "#col-todo-quickadd-input", "The first task")
    page("press", "Enter")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#lane-none-col-todo .card-title')]"
        ".some((el) => el.textContent === 'The first task')",
    )
    wait_for(card, "the card in the loose lane")
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == ""


def test_each_column_head_carries_its_columns_id(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    page("click", "#col-done-fold")
    heads = _js(page, "[...document.querySelectorAll('.col-head')].map((el) => el.id)")
    assert heads == [
        "col-todo-head",
        "col-working-head",
        "col-needs-you-head",
        "col-in-review-head",
        "col-done-head",
    ]
    for view in _tasks():
        assert _card_column(page, view), view["id"]


def test_a_summary_press_opens_no_drawer(board_at, monkeypatch):
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("hover", f"#{card}")
    button = f"card-{view['short']}-action-start"
    wait_for(lambda: _in_page(page, button), "the summary's button")
    # red-first: exempt the press is the same; it passed before only when the server answered late
    # The press starts the task, and its card then leaves this column with its summary: the
    # server's answer is held back until the summary has been looked at.
    act_route, posted, answer = shell._POSTS["/act"], threading.Event(), threading.Event()

    def held(row, body):
        posted.set()
        answer.wait(30)
        return act_route(row, body)

    monkeypatch.setitem(shell._POSTS, "/act", held)
    try:
        page("click", f"#{button}")
        assert posted.wait(20), "the press did not reach the server"
        # The press ran on the summary alone: no drawer, no selection, and the summary stays.
        assert _state(page, "state.drawer") is None
        assert _state(page, "state.selected") is None
        assert _in_page(page, f"summary-{view['short']}")
    finally:
        answer.set()
    # The start lands and moves the card to another column, which closes its summary: wait for
    # that, then the press ran on the summary alone, with no drawer and no selection.
    moved = f"state.tasks.find((each) => each.uid === {json.dumps(view['uid'])})?.column"
    wait_for(lambda: _state(page, moved) not in (None, view["column"]), "the started task to move")
    assert _state(page, "state.drawer") is None
    assert _state(page, "state.selected") is None


def test_a_shared_epics_head_opens_the_repo_in_view(board_at):
    page, seed = board_at("group=epic")
    [entry] = _epics()
    lane = _lane(entry)
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the first repo's epic drawer")
    assert _state(page, "state.drawer?.uid") == entry["uids"][0]

    page, _ = board_at("group=epic&repo=south")
    wait_for(lambda: _in_page(page, f"{lane}-open"), "the lane head under the filter")
    page("click", f"#{lane}-open")
    wait_for(lambda: _state(page, "state.drawer?.uid"), "the second repo's epic drawer")
    at = entry["repos"].index("south")
    assert _state(page, "state.drawer?.uid") == entry["uids"][at]


def _rgb(colour: str) -> tuple[int, int, int]:
    """A computed style's `rgb(...)` as (r, g, b)."""
    found = re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", colour)
    assert found is not None, colour
    red, green, blue = found.groups()
    return (int(red), int(green), int(blue))


def _colour(page, script: str) -> tuple[int, int, int]:
    """The `rgb(...)` the computed-style read answers, as (r, g, b)."""
    return _rgb(str(_js(page, script)))


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    """The WCAG contrast ratio of two colours."""

    def lum(rgb) -> float:
        channels = [c / 255 for c in rgb]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((lum(fg), lum(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _focused(page) -> str:
    """The id of the element that holds the focus, or its tag when it has no id."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def test_tab_walks_a_card_its_summary_and_the_next_card(board_at):
    """Real Tab presses: a card's focus reaches its summary's button, then the next card, and
    Shift+Tab walks back; the focus never lands on the page itself."""
    page, _ = board_at(repos=1, tasks=2)
    first, second = (f"card-{view['short']}" for view in _tasks())
    wait_for(lambda: _in_page(page, first), "the cards")
    page("click", "#col-todo-quickadd-input")
    assert _focused(page) == "col-todo-quickadd-input"

    page("press", "Tab")
    wait_for(lambda: _focused(page) == first, "Tab to reach the first card")
    wait_for(lambda: _in_page(page, f"summary-{first[5:]}"), "the summary to open")
    button = f"{first}-action-start"
    page("press", "Tab")
    wait_for(lambda: _focused(page) == button, "Tab to reach the summary's button")
    page("press", "Tab")
    wait_for(lambda: _focused(page) == second, "Tab to reach the next card")

    page("press", "Shift+Tab")
    wait_for(lambda: _focused(page) == first, "Shift+Tab back to the card")
    page("press", "Tab")
    wait_for(lambda: _focused(page) == button, "Tab to the button again")
    page("press", "Shift+Tab")
    wait_for(lambda: _focused(page) == first, "Shift+Tab from the button to the card")

    # On to the page's last stop, the second card's button: no press of the way rests on the page.
    for _ in range(3):
        page("press", "Tab")
        assert _focused(page) != "BODY", "the page itself took the focus"
    assert _focused(page) == f"{second}-action-start", _focused(page)


def _stop(page) -> tuple[str, bool]:
    """Where the focus rests a frame after a press: the element's id (its tag when it has none), and
    whether that is on the board, a card's summary included."""
    stop, on_board = _js(
        page,
        "new Promise((done) => requestAnimationFrame(() => { const el = document.activeElement;"
        " done([el?.id || el?.tagName || 'none', Boolean(el?.closest('.board-canvas, .card-summary'))]); }))",
    )
    return stop, on_board


def _walk(page, key: str) -> list[str]:
    """Real presses of `key` until the focus has crossed the board and left it: each stop, in order.
    The walk ends early at a stop that held the focus on the press before."""
    stops: list[str] = []
    crossing = False
    for _ in range(150):
        page("press", key)
        stop, on_board = _stop(page)
        stops.append(stop)
        if stops[-2:-1] == [stop] or (crossing and not on_board):
            break
        crossing = crossing or on_board
    return stops


@pytest.mark.parametrize("group", ["none", "epic"])
def test_tab_walks_every_card_of_the_seeded_board(board_at, seeded, group):
    """Real presses on the seeded board with Done unfolded, in each grouping: from the filter field
    Tab visits every card once, in page order, and leaves the board, and Shift+Tab walks them back.
    No stop holds the focus on two presses running, a card whose summary has no button included: an
    epic's bead, a Waiting, a Starting and a Done task."""
    seed = seeded()
    _stamp_close(seed, 1, seed.task("done", 1), 1)
    page, _ = board_at(f"group={group}")
    drawn = {
        f"card-{view['short']}"
        for view in _tasks()
        if not (group == "epic" and view["is_epic"]) and (view["column"] != "done" or board_seed.recent(view))
    }
    if group == "epic":
        # Idle epics start folded to their band: every lane opened first.
        wait_for(lambda: _in_page(page, "lanes-fold"), "the board")
        if _js(page, "document.getElementById('lanes-fold').textContent") == "Expand all":
            page("click", "#lanes-fold")
    else:
        wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "the board")
    for fold in _js(page, "[...document.querySelectorAll('.col-fold')].map((el) => el.id)"):
        page("click", f"#{fold}")

    def every_card():
        found = _js(page, "[...document.querySelectorAll('.board-canvas .card')].map((el) => el.id)")
        return found if set(found) == drawn else None

    cards = wait_for(every_card, "a card for every task shown")
    page("click", "#filter-input")
    back = cards[::-1]
    for key, expected in (("Tab", cards), ("Shift+Tab", back)):
        stops = _walk(page, key)
        # The board's last card is the page's last stop (the folded panel takes none): past it the
        # browser's own chrome has the keyboard, and the page's focus stays where it was, so the walk
        # back starts from the card before it.
        if key == "Tab" and stops[-2:] == [cards[-1], cards[-1]]:
            stops.pop()
            assert [stop for stop in stops if stop in drawn] == expected, (key, stops)
            back[:] = back[1:]
            continue
        assert all(a != b for a, b in zip(stops, stops[1:], strict=False)), f"{key} stayed on {stops[-1]}: {stops}"
        assert [stop for stop in stops if stop in drawn] == expected, (key, stops)
        assert not _stop(page)[1], f"{key} never left the board: {stops}"


def test_lanes_have_no_duplicate_ids(board_at):
    """By epic, each lane's columns carry ids of their own, and every `aria-controls` on the board
    names exactly one element."""
    page, _ = board_at("group=epic")
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes")
    dups = _js(
        page,
        "[...document.querySelectorAll('.board-canvas [id]')].map((el) => el.id)"
        ".filter((id, at, all) => all.indexOf(id) !== at)",
    )
    assert dups == [], dups
    stray = _js(
        page,
        "[...document.querySelectorAll('.board-canvas [aria-controls]')]"
        ".filter((el) => document.querySelectorAll('#' + CSS.escape(el.getAttribute('aria-controls'))).length !== 1)"
        ".map((el) => el.id)",
    )
    assert stray == [], stray


def test_epics_of_one_slug_share_no_id(board_at, seeded):
    """Two epics whose titles come to one slug, and two whose titles hold no ASCII letter or digit:
    each lane's ids come from its epic's own bead, so no id repeats in the page and every
    `aria-controls` names one element."""
    seed = seeded()
    bd = seed.repos[0].tracker.bd
    for title in ("Ship v1.0", "Ship v1 0", "修正する", "設計する"):
        bd.create(f"A child of {title}", parent=bd.create(title, kind="epic"))
    board.refresh(seed.repos[0].project)
    page, _ = board_at("group=epic")
    lanes = "[...document.querySelectorAll('.lane')].map((el) => el.id)"
    repeated = (
        "[...new Set([...document.querySelectorAll('[id]')].map((el) => el.id)"
        ".filter((id, at, all) => all.indexOf(id) !== at))]"
    )
    wait_for(lambda: len(_js(page, lanes)) == 6, "the five epics' lanes and the loose one")
    assert _js(page, repeated) == []
    stray = _js(
        page,
        "[...document.querySelectorAll('[aria-controls]')]"
        ".filter((el) => document.querySelectorAll('#' + CSS.escape(el.getAttribute('aria-controls'))).length !== 1)"
        ".map((el) => el.id)",
    )
    assert stray == [], stray
    assert _js(page, lanes) == [*(_lane(entry) for entry in _epics()), "lane-none"]

    # Two more made while the page is open: no snapshot names their beads, and their lanes share no id.
    for title in ("Plan a.b", "Plan a b"):
        bd.create(f"A child of {title}", parent=bd.create(title, kind="epic"))
    board.refresh(seed.repos[0].project)
    board_stream.watched(seed.repos[0].project)
    wait_for(lambda: len(_js(page, lanes)) == 8, "the two new epics' lanes")
    assert _js(page, repeated) == []


def _resting_box(page, tip: str) -> dict:
    """The tip's box once two reads a frame apart agree, with the window's size and whether the
    element at the box's centre is the tip itself."""
    read = (
        "new Promise((done) => requestAnimationFrame(() => {"
        f" const tip = document.getElementById({json.dumps(tip)});"
        " if (!tip) return done(null);"
        " const box = tip.getBoundingClientRect();"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " done({ left: box.left, top: box.top, right: box.right, bottom: box.bottom,"
        " wide: document.documentElement.clientWidth, high: document.documentElement.clientHeight,"
        " onTop: tip.contains(at) }); }))"
    )
    seen: list = []

    def rests():
        seen.append(_js(page, read))
        return seen[-1] if len(seen) > 1 and seen[-1] == seen[-2] else None

    return wait_for(rests, f"{tip} to rest")


@pytest.mark.parametrize("width", [375, 1280])
def test_a_columns_tip_is_never_cut(board_at, width):
    """At a phone's width and a desktop's, each column's tip opened with the pointer on its head,
    the view scrolled to each end first: the tip's box lies wholly inside the window, the
    element at its centre is the tip (nothing is drawn over it), and it adds no sideways scroll."""
    page, _ = board_at()
    page("set", "viewport", str(width), "800")
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    scroll = "[document.querySelector('.board-view').scrollWidth, document.documentElement.scrollWidth]"
    idle = _js(page, scroll)
    for end in ("start", "end"):
        for col in COL_ID.values():
            tip = _open_tip(page, f"{col}-head", end)
            box = _resting_box(page, tip)
            where = (col, end, box)
            assert box["right"] > box["left"] and box["bottom"] > box["top"], where
            assert box["left"] >= 0 and box["right"] <= box["wide"], where
            assert box["top"] >= 0 and box["bottom"] <= box["high"], where
            assert box["onTop"], where
            assert _js(page, scroll) == idle, where
            _close_tip(page, tip)


def test_the_marks_and_the_tag_keep_their_contrast(board_at, seeded):
    """In the dark and the light theme, every state's own card and summary: the dot against its card
    (3:1, a mark that is no text) and the state's label against its summary (4.5:1). In the light
    theme, the relation tag against its card."""
    seed = seeded()
    for state in ("done", "cancelled"):
        _stamp_close(seed, 1, seed.task(state, 1), 1)
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-done-fold"), "the board")
    page("click", "#col-done-fold")
    shown = {state: _view(seed, state) for state in views.COLUMNS}
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        for state, view in shown.items():
            card, summary = f"card-{view['short']}", f"summary-{view['short']}"
            wait_for(lambda card=card: _in_page(page, card), f"the {state} card")
            page("focus", f"#{card}")
            wait_for(lambda summary=summary: _in_page(page, summary), f"the {state} summary")
            dot, ground, label, panel = (
                _rgb(colour)
                for colour in _js(
                    page,
                    f"(() => {{ const card = document.getElementById('{card}');"
                    f" const label = document.querySelector('#{summary} .summary-label');"
                    " const paint = (el, what) => getComputedStyle(el)[what];"
                    " return [paint(card.querySelector('.card-dot'), 'backgroundColor'), paint(card, 'backgroundColor'),"
                    " paint(label, 'color'), paint(label.closest('.card-summary'), 'backgroundColor')]; })()",
                )
            )
            for what, ratio, floor in (("dot", _contrast(dot, ground), 3), ("label", _contrast(label, panel), 4.5)):
                if ratio < floor:
                    low.append(f"{theme} {state} {what} {ratio:.2f}")
    assert low == [], low

    page("set", "media", "light")
    south = seed.repos[1]
    [dependent] = [b["id"] for b in south.tracker.bd.beads.values() if b["title"] == "Backfill the seed's notes"]
    view = next(v for v in _tasks() if v["id"] == dependent)
    done = _view(seed, "done", repo=1)
    page("scrollintoview", f"#card-{view['short']}")
    page("click", f"#card-{view['short']}")
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection")
    tag = f"card-{done['short']}-relation"
    ground = _js(
        page,
        f"(() => {{ const el = document.getElementById('{tag}');"
        f" const own = getComputedStyle(el).backgroundColor;"
        f" return /^rgba\\(.*[, ]0\\)$|^rgba\\(.*0\\)$/.test(own) ?"
        f" getComputedStyle(el.closest('.card')).backgroundColor : own; }})()",
    )
    found = re.fullmatch(r"rgba?\((\d+), (\d+), (\d+)[,)]", str(ground))
    assert found is not None, ground
    bg = (int(found[1]), int(found[2]), int(found[3]))
    ratio = _contrast(
        _colour(page, f"getComputedStyle(document.getElementById('{tag}')).color"),
        bg,
    )
    assert ratio >= 4.5, f"the relation tag: {ratio:.2f}"


def test_the_floating_panels_take_their_shadow_from_the_theme(board_at):
    """A shadow drawn from the palette changes with the theme; a literal colour would not."""
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")

    def shadows(panel: str) -> dict[str, str]:
        found = {}
        for theme in ("dark", "light"):
            page("set", "media", theme)
            found[theme] = _js(page, f"getComputedStyle(document.getElementById({json.dumps(panel)})).boxShadow")
        return found

    # The summary first: a click opens the drawer, and no summary opens on a hover after that.
    summary = f"summary-{view['short']}"
    page("hover", f"#{card}")
    wait_for(lambda: _in_page(page, summary), "the summary")
    summary_shadow = shadows(summary)
    # The selection bar no longer floats: it has its own slot under the view, and no shadow.
    assert summary_shadow["dark"] != summary_shadow["light"], "the summary's shadow is one colour in both themes"


def test_a_virtualised_column_keeps_the_card_gap(board_at):
    """Cards a virtual column draws stand as far apart as the `.col` gap of the plain columns."""
    page, _ = board_at(repos=1, tasks=300)
    wait_for(lambda: _in_page(page, "card-1"), "the first card")
    gap = _js(
        page,
        "(() => { const cards = document.querySelectorAll('#col-todo .card');"
        " return cards[1].getBoundingClientRect().top - cards[0].getBoundingClientRect().bottom; })()",
    )
    declared = float(_js(page, "getComputedStyle(document.getElementById('col-todo')).rowGap").removesuffix("px"))
    assert declared > 0 and abs(gap - declared) < 1, f"virtualised gap {gap} vs declared {declared}"


def test_the_summary_names_itself(board_at):
    """The summary's dialog carries an accessible name: the task's own id."""
    page, seed = board_at()
    view = _view(seed, "ready")
    card = f"card-{view['short']}"
    wait_for(lambda: _in_page(page, card), "the card")
    page("hover", f"#{card}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary")
    label = _js(page, f"document.getElementById({json.dumps(summary)}).getAttribute('aria-labelledby') ?? ''")
    assert label, "the summary's dialog has no name"
    named = _js(page, f"document.getElementById({json.dumps(label)})?.textContent ?? ''")
    assert view["id"] in named, (label, named)
