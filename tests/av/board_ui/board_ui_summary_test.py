"""The card summary in a real Chrome: hover and selection, what the summary says, and its press
opening no drawer. The seeded board and the page come from this directory's conftest."""

import json
import threading

import pytest
from avlib import act
from avlib.board import live
from avlib.routes import board_stream, shell
from board_ui_support import (
    card_in as _card_in,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    register_owner as _owner,
)
from board_ui_support import (
    store_state as _state,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def test_hover_shows_the_summary_and_primary_action(board_at, seeded):
    seed = seeded()
    bd = seed.repos[0].tracker.bd
    bead = bd.create("Summarise the hover", description="The first line.\nA second line.\n")
    live.refresh(seed.repos[0].project)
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
    live.refresh(south.project)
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


def test_a_summary_press_opens_no_drawer(board_at, monkeypatch):
    _owner()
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
