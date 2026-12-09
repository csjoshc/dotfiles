"""The Board view's layout at a desktop's 1280x800, in a real Chrome driven by agent-browser: cards that
wrap their titles and keep their tags clear of them, columns that keep their width beside the drawer,
sticky column heads, epic lanes that fold, a selection bar and dimming only for a selection with a chain,
a summary that stays in its card's column, Done's one caption, the empty board's welcome, and the
refusal toast's width and colours. The seeded board and the page come from this directory's conftest.
"""

import json

import pytest
from avlib import board, views
from avlib.board import joined
from board_ui_support import (
    box as _box,
)
from board_ui_support import in_page as _in_page
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import tasks as _views
from board_waits import shown, until
from browser_support import wait_for

COLUMNS = ("col-todo", "col-working", "col-needs-you", "col-in-review", "col-done")

# The WCAG contrast of an element's text on the ground painted under it: the first ancestor's
# background that is not transparent. Colours are computed `rgb()`/`rgba()`; an alpha is not blended.
_CONTRAST = """((el) => {
  const rgb = (text) => text.match(/[\\d.]+/g).map(Number);
  const opaque = (text) => { const c = rgb(text); return c.length < 4 || c[3] > 0; };
  let at = el;
  while (at && !opaque(getComputedStyle(at).backgroundColor)) at = at.parentElement;
  const ground = at ? getComputedStyle(at).backgroundColor : 'rgb(255, 255, 255)';
  const lum = (text) => {
    const [r, g, b] = rgb(text).slice(0, 3).map((c) => c / 255)
      .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [hi, lo] = [lum(getComputedStyle(el).color), lum(ground)].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
})"""


def _desktop(page) -> None:
    page("set", "viewport", "1280", "800")
    until(page, "document.querySelector('[id$=\"col-todo\"]') !== null", "the board", seconds=30)


def _open(page, short: str) -> None:
    """Click the task's card, which selects it and opens its drawer."""
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    shown(page, f"drawer-{short}")


def test_a_long_title_wraps_to_two_lines_and_the_tag_sits_under_it(board_at, seeded):
    seed = seeded()
    long = "Wire the board's filter bar through every repo the owner keeps, with its counts and its facets"
    bead = seed.repos[0].tracker.bd
    waiting = seed.task("waiting")
    bead.beads[waiting]["title"] = long
    board.refresh(seed.repos[0].project)
    page, _ = board_at()
    _desktop(page)
    view = _view(seed, "waiting")
    card = f"card-{view['short']}"
    shown(page, card, "the card")
    _open(page, _view(seed, "ready")["short"])
    until(
        page,
        f"document.getElementById('{card}-relation').textContent !== ''",
        "the tag",
        seconds=30,
    )

    title = _box(page, f"#{card} .card-title")
    line = float(_js(page, f"parseFloat(getComputedStyle(document.querySelector('#{card} .card-title')).lineHeight)"))
    assert 1.5 * line < title["height"] <= 2 * line + 1, (title, line)
    tag = _box(page, f"#{card}-relation")
    assert tag["top"] >= title["bottom"] - 1, (tag, title)
    assert tag["left"] >= title["left"] - 1, (tag, title)

    # The summary holds what the card cuts. The waiting card sorts after the ready ones.
    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    shown(page, f"summary-{view['short']}", "the summary")
    assert _js(page, f"document.querySelector('#summary-{view['short']} .summary-title').textContent") == long


@pytest.mark.board_smoke
def test_beside_the_drawer_each_column_keeps_its_width_and_the_board_scrolls(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    _open(page, _view(seed, "ready")["short"])
    for col in COLUMNS:
        # A column with no card is a slim rail, and leaves its width to the others.
        if not _js(page, f"document.getElementById('{col}-head').classList.contains('rail')"):
            assert _box(page, f"#{col}")["width"] >= 219, col
    sideways = _js(page, "(() => { const v = document.querySelector('.board-view'); return v.scrollWidth > v.clientWidth; })()")
    assert sideways, "the board does not scroll under the drawer"
    view, drawer = _box(page, ".board-view"), _box(page, ".board-drawer")
    assert view["right"] <= drawer["left"] + 1, (view, drawer)


def test_each_column_scrolls_on_its_own_under_its_head(board_at):
    """At a desktop's width the board fits the view: the view itself scrolls no way up or down, and
    a long To do scrolls alone, its head, its Add task button and the other columns' heads standing still."""
    page, _ = board_at(repos=1, tasks=120)
    _desktop(page)
    wait_for(lambda: _in_page(page, "card-1"), "the cards")
    view = "document.querySelector('.board-view')"
    assert _js(page, f"{view}.scrollHeight <= {view}.clientHeight"), "the board's view scrolls up and down"
    heads = {col: _box(page, f"#{col}-head") for col in COLUMNS}
    add = _box(page, "#col-todo-add")
    top = _js(page, "(() => { const c = document.getElementById('col-todo'); c.scrollTop = 600; return c.scrollTop; })()")
    assert top == 600, top
    for col in COLUMNS:
        assert _box(page, f"#{col}-head") == heads[col], col
    assert _box(page, "#col-todo-add") == add
    assert _js(page, f"{view}.scrollTop") == 0



def test_epic_lanes_share_one_sticky_row_of_heads_and_each_folds(board_at_readonly):
    page, _ = board_at_readonly("group=epic")
    _desktop(page)
    wait_for(lambda: _js(page, "document.querySelectorAll('.lane').length") > 1, "the lanes")
    assert _js(page, "document.querySelectorAll('.col-head').length") == len(COLUMNS)
    assert _js(page, "document.querySelector('.col-heads .col-head')?.id") == "col-todo-head"
    # The loose lane: open from the first, where an idle epic's starts folded.
    lane = _js(page, "document.querySelector('#lane-none .lane-toggle').id").removesuffix("-toggle")
    assert _js(page, f"document.getElementById('{lane}-toggle').getAttribute('aria-expanded')") == "true"
    page("click", f"#{lane}-toggle")
    wait_for(
        lambda: _js(page, f"document.getElementById('{lane}-toggle').getAttribute('aria-expanded')") == "false",
        "the lane to fold",
    )
    assert not _js(page, f"document.getElementById('{lane}-cols').checkVisibility()")
    page("click", f"#{lane}-toggle")
    wait_for(lambda: _js(page, f"document.getElementById('{lane}-cols').checkVisibility()"), "the lane to open")



def test_a_selection_with_no_chain_draws_no_bar_and_dims_nothing(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    view = _view(seed, "working")
    assert not view["needs"] and not view["dependents"], view
    _open(page, view["short"])
    assert _js(page, "window.__board.getState().selected") == view["uid"]
    assert not _in_page(page, "selection-bar")
    assert _js(page, "document.querySelectorAll('.card.dim').length") == 0



def test_the_bar_stays_in_the_board_and_dimmed_text_keeps_its_contrast(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    _open(page, _view(seed, "ready")["short"])
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    bar, view = _box(page, "#selection-bar"), _box(page, ".board-view")
    assert view["left"] <= bar["left"] and bar["right"] <= view["right"], (bar, view)
    # In its own slot under the view: over no card.
    assert bar["top"] >= view["bottom"] - 1, (bar, view)
    assert _js(page, "document.querySelectorAll('.card.dim').length") > 0
    # Opacity would fade the text with the card; the contrast read below does not see it.
    faded = _js(page, "[...document.querySelectorAll('.card.dim')].filter((el) => getComputedStyle(el).opacity !== '1').length")
    assert faded == 0, faded
    low = []
    for theme in ("light", "dark"):
        page("set", "media", theme)
        for part in ("card-id", "card-title"):
            ratios = _js(page, f"[...document.querySelectorAll('.card.dim .{part}')].map({_CONTRAST})")
            low += [f"{theme} {part} {ratio:.2f}" for ratio in ratios if ratio < 4.5]
    assert low == [], low



def test_the_summary_opens_beside_its_card(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    for state in ("ready", "working", "needs_you"):
        view = _view(seed, state)
        card = f"card-{view['short']}"
        page("hover", f"#{card}")
        summary = f"summary-{view['short']}"
        wait_for(lambda summary=summary: _in_page(page, summary), summary)
        page("wait", "400")
        own, popup = _box(page, f"#{card}"), _box(page, f"#{summary}")
        # Beside the card, so it covers no card of the card's own column.
        assert popup["left"] >= own["right"] - 1 or popup["right"] <= own["left"] + 1, (state, own, popup)
        page("mouse", "move", "1", "1")
        wait_for(lambda summary=summary: not _in_page(page, summary), f"{summary} to close")



def test_done_says_one_caption_that_agrees_with_its_count(board_at_readonly):
    page, _ = board_at_readonly()
    _desktop(page)
    wait_for(lambda: _in_page(page, "col-done-fold"), "Done's fold")
    count = int(_js(page, "document.querySelector('#col-done-head .col-count').textContent"))
    shown = _js(page, "document.querySelectorAll('#col-done .card').length")
    caption = _js(page, "document.querySelector('#col-done .fold-note').textContent")
    assert caption == f"{count - shown} done · hidden — Show done", caption
    assert _js(page, "document.querySelectorAll('#col-done .fold-note').length") == 1
    page("click", "#col-done-fold")
    wait_for(lambda: _js(page, "document.getElementById('col-done-fold').textContent") == "Hide done", "Done to unfold")
    assert _js(page, "document.querySelectorAll('#col-done .fold-note').length") == 1



def test_an_empty_board_says_what_a_task_is(board_at):
    page, _ = board_at(repos=1, tasks=0)
    _desktop(page)
    wait_for(lambda: _in_page(page, "board-welcome"), "the welcome")
    said = _js(page, "document.getElementById('board-welcome').textContent")
    assert said == "Tasks you start here run a coding agent in its own worktree. Add one to begin.", said
    # An empty Done shows no caption: a bare Show done would unfold nothing.
    assert _js(page, "document.querySelectorAll('#col-done .fold-note').length") == 0



def test_a_refusal_toast_is_one_short_line_in_the_errors_colours(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    view = _view(seed, "ready")
    said = "Nothing started: codex cannot start here: codex is not installed."
    _js(
        page,
        "(() => { window.__board.dispatch({ type: 'settled', uid: "
        + json.dumps(view["uid"])
        + ", verb: 'start', said: "
        + json.dumps(said)
        + ", done: false }); return 1; })()",
    )
    wait_for(lambda: _js(page, "document.querySelectorAll('#toasts .toast').length") == 1, "the toast")
    toast, words = _box(page, "#toasts .toast"), _box(page, "#toasts .toast-said")
    close = _box(page, "#toasts .toast-close")
    rem = float(_js(page, "parseFloat(getComputedStyle(document.documentElement).fontSize)"))
    assert toast["width"] <= 40 * rem + 1, toast
    assert close["left"] - words["right"] <= 2 * rem, (words, close)
    error = _js(
        page,
        "(() => { const probe = document.createElement('i');"
        " probe.style.color = getComputedStyle(document.documentElement).getPropertyValue('--error').trim()"
        " || getComputedStyle(document.documentElement).getPropertyValue('--err').trim();"
        " document.body.append(probe); const c = getComputedStyle(probe).color; probe.remove(); return c; })()",
    )
    assert _js(page, "getComputedStyle(document.querySelector('#toasts .toast')).borderTopColor") == error



def _meta(page, short: str) -> dict:
    """What a card's row of marks says: each chip's class and text, in order."""
    return _js(
        page,
        f"[...document.querySelectorAll('#card-{short} .card-meta > *')]"
        ".filter((el) => el.textContent).map((el) => [el.className, el.textContent])",
    )


def test_a_card_shows_its_title_over_its_marks(board_at_readonly, read_only_seeded):
    seed = read_only_seeded()
    page, _ = board_at_readonly()
    _desktop(page)
    for state in ("waiting", "held", "failed", "stopped", "working", "in_review"):
        view = _view(seed, state)
        wait_for(lambda view=view: _in_page(page, f"card-{view['short']}"), view["id"])
        title, meta = _box(page, f"#card-{view['short']} .card-title"), _box(page, f"#card-{view['short']} .card-meta")
        assert title["bottom"] <= meta["top"] + 1, (state, title, meta)
    said = {state: _meta(page, _view(seed, state)["short"]) for state in ("waiting", "held", "failed", "stopped")}
    chips = {state: [text for name, text in marks if "card-sub" in name] for state, marks in said.items()}
    assert chips == {
        "waiting": [_view(seed, "waiting")["label"]],
        "held": ["Claimed outside"],
        "failed": ["Failed"],
        "stopped": ["Stopped"],
    }, chips
    working = _view(seed, "working")
    assert ["card-chip card-agent", working["agent"]["harness"]] in _meta(page, working["short"])
    review = _view(seed, "in_review")
    assert [name for name, _ in _meta(page, review["short"])][:2] == ["card-id", "card-pr"]
    assert _js(page, f"document.getElementById('card-{review['short']}-pr').textContent") == f"#{review['pr']['number']}"
    # Ungrouped, a task in an epic carries the epic's title.
    epic = next(view for view in _views() if view["epic"] and not view["is_epic"])
    titles = {entry["key"]: entry["title"] for entry in views.snapshot(joined.gather())["epics"]}
    assert ["card-chip card-epic", titles[epic["epic"]]] in _meta(page, epic["short"])



def test_a_draft_pull_request_says_draft_on_its_card(board_at, seeded):
    seed = seeded()
    for pull in seed.host.pulls:
        pull["isDraft"] = True
    for repo in seed.repos:
        board.refresh(repo.project)
    review = _view(seed, "in_review")
    assert review["pr"]["state"] == "draft", review["pr"]
    page, _ = board_at()
    _desktop(page)
    pr = f"card-{review['short']}-pr"
    wait_for(lambda: _in_page(page, pr), "the card's pull request")
    assert _js(page, f"document.getElementById('{pr}').textContent") == f"#{review['pr']['number']}Draft"



def test_an_unreadable_repo_is_said_above_the_lanes(board_at, seeded, monkeypatch):
    seed = seeded()
    south = seed.repos[1]
    monkeypatch.setattr(south.tracker, "read", lambda *args: None)
    page, _ = board_at()
    _desktop(page)
    wait_for(lambda: _in_page(page, "board-unread"), "the warning")
    said = _js(page, "document.getElementById('board-unread').textContent")
    assert said.startswith(f"The board can't read {south.name}: "), said
    warning, lanes = _box(page, "#board-unread"), _box(page, ".lane-cols")
    assert warning["bottom"] <= lanes["top"], (warning, lanes)
    # Under a filter on the repo that reads, the warning goes.
    north = json.dumps(seed.repos[0].key)
    page("eval", f"window.__board.dispatch({{ type: 'setFilter', field: 'repo', value: {north} }})")
    wait_for(lambda: not _in_page(page, "board-unread"), "the warning to go under the filter")



def test_with_every_repo_shown_the_new_task_dialog_picks_its_repo(board_at, seeded):
    seed = seeded()
    north, south = seed.repos
    page, _ = board_at()
    _desktop(page)
    wait_for(lambda: _in_page(page, "col-todo-add"), "the Add task button")
    page("click", "#col-todo-add")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title")
    options = "[...document.getElementById('new-task-repo').options].map((o) => o.value)"
    wait_for(lambda: _js(page, options) == [north.key, south.key], "the repo select to list both repos")
    assert page("get", "value", "#new-task-repo")["value"] == north.key
    page("select", "#new-task-repo", south.key)
    page("fill", "#new-task-title", "Picked for south")
    page("click", "#new-task-create")
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed word")
    wait_for(
        lambda: any(bead["title"] == "Picked for south" for bead in south.tracker.bd.beads.values()),
        "the task in south",
    )
    assert not any(bead["title"] == "Picked for south" for bead in north.tracker.bd.beads.values())
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
    # Under a repo filter the dialog opens seeded with that repo.
    page("eval", f"window.__board.dispatch({{ type: 'setFilter', field: 'repo', value: {json.dumps(north.key)} }})")
    page("click", "#col-todo-add")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title under the filter")
    assert page("get", "value", "#new-task-repo")["value"] == north.key
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")

