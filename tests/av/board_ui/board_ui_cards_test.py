"""The Board view's columns and cards in a real Chrome driven by agent-browser: minimal cards, column
heads and explanations, the folded Done column, virtualised long columns, and the marks' contrast.
A starting state is reached through the address or an id of the frame, never through a control
another ticket draws. The seeded board and the page come from this directory's conftest."""

import json
import re

import board_seed
import pytest
from avlib import views
from avlib.act import hooks
from avlib.board import live
from avlib.routes import board_stream
from board_ui_support import (
    card_column as _card_column,
)
from board_ui_support import (
    close_ago as _close_ago,
)
from board_ui_support import (
    colour_of as _colour,
)
from board_ui_support import (
    contrast as _contrast,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    read as _read,
)
from board_ui_support import (
    rgb as _rgb,
)
from board_ui_support import (
    stamp_close as _stamp_close,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_waits import until
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])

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


def _cards(page, views: list[dict]) -> dict[str, dict | None]:
    """Each task's card as the page draws it, in one round trip for the whole board: the column it is
    in, and the title with the id first of the marks under it; None when no card is drawn. Done is
    unfolded when this is read: an older close draws none."""
    reads = {}
    for view in views:
        card = json.dumps(f"card-{view['short']}")
        reads[view["short"]] = (
            f"(() => {{ const card = document.getElementById({card}); if (!card) return null;"
            " return { col: card.closest('.col')?.dataset.col ?? null,"
            " title: card.querySelector('.card-title')?.textContent ?? null,"
            " mark: card.querySelector('.card-meta .card-id')?.textContent ?? null }; })()"
        )
    return _read(page, **reads)



def _open_tip(page, head: str, end: str = "") -> str:
    """Open a column's tip with the pointer on its head and answer the tip's id; the view is
    scrolled sideways to `end` (its start or its end) first when one is named. The head is no tab
    stop: a screen reader hears what the tip says as the head's description."""
    tip = f"{head.removesuffix('-head')}-tip"
    if end:
        left = "0" if end == "start" else "view.scrollWidth"
        _js(page, f"(() => {{ const view = document.querySelector('.board-view'); view.scrollLeft = {left}; return 1; }})()")
    page("hover", f"#{head}")
    until(page, f"document.getElementById({json.dumps(tip)}) !== null", f"the tip of {head}")
    return tip


def _close_tip(page, tip: str) -> None:
    """Take the pointer and the focus off the head and wait for its tip to go."""
    page("mouse", "move", "1", "1")
    _js(page, "document.activeElement?.blur()")
    until(page, f"document.getElementById({json.dumps(tip)}) === null", f"{tip} to close")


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


def test_five_columns_of_minimal_cards(board_at):
    page, seed = board_at()
    until(page, "document.getElementById('col-todo') !== null", "the board to load")
    page("click", "#col-done-fold")
    until(page, "!document.getElementById('col-done').classList.contains('folded')", "Done to unfold")
    heads = _js(page, "[...document.querySelectorAll('.col-head')].map((el) => el.id)")
    assert heads == HEADS
    assert _js(page, "[...document.querySelectorAll('.col')].map((el) => el.id)") == [*COL_ID.values()]
    views = _tasks()
    drawn = _cards(page, views)
    for view in views:
        card = drawn[view["short"]]
        if view["column"] == "done" and not board_seed.recent(view):
            assert card is None, view["id"]
            continue
        assert card is not None and card["col"] == view["column"], view["id"]
        # The title on top, the id first of the marks under it.
        assert (card["title"], card["mark"]) == (view["title"], view["id"])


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


def test_nothing_is_draggable(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo"), "the board")
    # red-first: exempt a preservation check — the stubs were no less draggable
    assert _js(page, "document.querySelectorAll('[draggable=\"true\"]').length") == 0
    assert not _js(page, "[...document.querySelectorAll('.card')].some((el) => el.draggable)")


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
    assert page("is", "visible", "#col-todo-add")["visible"]
    assert not _in_page(page, "board-no-match")
    assert not _in_page(page, "new-task-landed")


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
    live.refresh(seed.repos[0].project)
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
