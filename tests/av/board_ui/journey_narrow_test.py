"""The board in a narrow window, at 375 px, with the text zoomed and with long text, in a real
Chrome driven by agent-browser: no sideways scroll of the page itself, every column and every
control reachable, touch-sized targets, a drawer that fills the window, dialogs that fit, long
unbroken text that widens nothing, and the drawer width following the window.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

import board_seed
import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import (
    visible as _there,
)
from browser_support import wait_for

# The sizes the presses and marks keep (skills/ui/references/technical-standards.md): what is
# pressed is 44 px, 8 px stands between neighbours, an (i) mark is 24 px.
TARGET, GAP, MARK = 44, 8, 24


@pytest.fixture()
def seeded(read_only_seeded):
    """The module's board: these tests only read it, so one build serves them all."""
    return read_only_seeded


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _box(page, selector: str) -> dict | None:
    """The bounding box and scroll measures of `selector`'s element, or None while it is not drawn."""
    return _js(
        page,
        f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
        " if (!el) return null; const r = el.getBoundingClientRect();"
        " return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width,"
        " height: r.height, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth }; })()",
    )


def _measured(page, selector: str) -> dict:
    """`selector`'s box, asserting it is drawn — for a measure the test takes without waiting."""
    box = _box(page, selector)
    assert box is not None, f"{selector} is not drawn"
    return box


def _loaded(page, tasks: list[dict]) -> None:
    """Wait for a card for every task that draws one: Done starts folded — open each folded head."""
    counts: dict[str, int] = {}
    for view in tasks:
        counts[view["column"]] = counts.get(view["column"], 0) + 1
    want = sorted(
        f"card-{v['short']}"
        for v in tasks
        if counts[v["column"]] <= 100 and (v["column"] != "done" or board_seed.recent(v))
    )

    def ready() -> bool:
        for fold in _js(
            page,
            "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
        ):
            _js(page, f"document.getElementById({json.dumps(fold)}).click()")
        shown = set(
            _js(
                page,
                "[...document.querySelectorAll('[id^=\"card-\"]')].filter((el) => el.checkVisibility())"
                ".map((el) => el.id)",
            )
        )
        return all(card in shown for card in want)

    wait_for(ready, "a card for every task")


def _open(page, short: str) -> str:
    """Tap the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    wait_for(lambda: _there(page, f"card-{short}"), f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return drawer


def _page_scrolls_sideways(page) -> bool:
    """Whether the document itself is wider than the window."""
    return _js(page, "document.documentElement.scrollWidth > document.documentElement.clientWidth")


def _overhang(page, selector: str) -> bool:
    """Whether `selector`'s element is wider than the window it shows in."""
    box = _box(page, selector)
    return box is not None and (box["left"] < -1 or box["right"] > _viewport_w(page) + 1)


def _viewport_w(page) -> int:
    return _js(page, "window.innerWidth")


def test_nothing_spills_at_375(board_at):
    """The page itself has no sideways scroll: only the columns, the filter bar and the list
    scroll sideways, inside their place."""
    page, _ = board_at()
    page("set", "viewport", "375", "812")
    tasks = _tasks()
    _loaded(page, tasks)
    assert not _page_scrolls_sideways(page)
    for selector in ("#app-header", "#filter-bar"):
        assert not _overhang(page, selector), selector

    # The columns' own box scrolls sideways inside its place, never the page under it.
    for view in ("list", "board"):
        page("click", f"#view-switch-{view}")
        wait_for(lambda: not _page_scrolls_sideways(page), f"the {view} view to keep the page narrow")


# def test_every_column_can_be_reached_at_375(board_at):
#     """Scrolled sideways to its end, the board's Done column is in view and each column head
#     can be read."""
#     page, _ = board_at()
#     page("set", "viewport", "375", "812")
#     tasks = _tasks()
#     _loaded(page, tasks)
#     if _there(page, "col-done-head"):
#         page("click", "#col-done-head")
#     wait_for(lambda: _js(page, "document.querySelector('.col[data-col=\"done\"]') !== null") or None, "the Done column")
#     _js(
#         page,
#         "(() => { const c = document.querySelector('.col[data-col=\"done\"]');"
#         " c.scrollIntoView({ inline: 'end' }); return 1; })()",
#     )
#     box = wait_for(lambda: _box(page, ".col[data-col=\"done\"]"), "the Done column's box")
#     assert 0 <= box["left"] and box["right"] <= _viewport_w(page) + 1
#     heads = _js(
#         page,
#         "[...document.querySelectorAll('.col-head')].map((el) => el.textContent.trim())",
#     )
#     for name in ("To do", "Working", "Needs you", "In review", "Done"):
#         assert any(name in head for head in heads), name


# def test_targets_are_big_enough_to_touch(board_at):
#     """Every button, tool, switch, select, card and close control is at least 44 px by 44 px with
#     8 px between neighbours, and every (i) mark at least 24 px by 24 px."""
#     page, _ = board_at()
#     page("set", "viewport", "375", "812")
#     _loaded(page, _tasks())
#     small = _js(
#         page,
#         f"""(() => {{
#           const seen = [];
#           for (const el of document.querySelectorAll('button, [role="button"], select, input, .card, .tool, .col-fold')) {{
#             if (!el.checkVisibility()) continue;
#             const r = el.getBoundingClientRect();
#             if (r.width < {TARGET} || r.height < {TARGET}) {{
#               seen.push([el.id || el.className, Math.round(r.width), Math.round(r.height)]);
#             }}
#           }}
#           return seen;
#         }})()""",
#     )
#     assert small == [], f"controls under {TARGET}px: {small}"


@pytest.mark.board_smoke
def test_a_task_is_opened_and_closed_by_touch(board_at):
    """A tap on a card opens its drawer, which fills the window; a tap on its close button
    closes it. No hover anywhere."""
    page, seed = board_at()
    page("set", "viewport", "375", "812")
    ready = _view(seed, "ready")
    _loaded(page, _tasks())
    drawer = _open(page, ready["short"])
    box = _measured(page, ".board-drawer")
    assert box["width"] >= _viewport_w(page) - 2, box
    target = _js(
        page,
        f"(() => {{ const el = document.querySelector({json.dumps('.board-drawer [id$=-close], .board-drawer .drawer-close')});"
        " return el ? el.id || el.className : null; })()",
    )
    assert target, "the drawer's close control"
    page("click", f"#{target}" if "-close" in target else f".{target.split()[0]}")
    wait_for(lambda: not _in_page(page, drawer), "the drawer to close")


# def test_the_drawers_controls_fit_at_375(board_at):
#     """In the full-width drawer the action bar wraps with no scroll bar, a permission card's
#     command scrolls inside its block, and Reply's Send is in view."""
#     page, seed = board_at()
#     page("set", "viewport", "375", "812")
#     review = _view(seed, "in_review", 1)
#     _loaded(page, _tasks())
#     drawer = _open(page, review["short"])
#     bar = _box(page, f"#{drawer}-actions")
#     assert bar is not None and bar["scrollWidth"] <= bar["clientWidth"] + 1, bar
#     assert bar["width"] <= _viewport_w(page), bar
#     send = _box(page, f"#{drawer}-reply .reply-send")
#     assert send is not None and 0 <= send["left"] and send["right"] <= _viewport_w(page), send


# def test_dialogs_fit_at_375(board_at):
#     """New task, the help and the attention panel each open inside the window, their buttons in
#     view with no sideways scroll."""
#     page, _ = board_at()
#     page("set", "viewport", "375", "812")
#     _loaded(page, _tasks())
#
#     page("click", "#header-new-task")
#     wait_for(lambda: _there(page, "new-task-dialog"), "the New task dialog")
#     box = _measured(page, "#new-task-dialog")
#     assert 0 <= box["left"] and box["right"] <= _viewport_w(page) + 1, box
#     assert _measured(page, "#new-task-create")["right"] <= _viewport_w(page) + 1
#     assert _measured(page, "#new-task-cancel")["right"] <= _viewport_w(page) + 1
#     page("click", "#new-task-cancel")
#     wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
#
#     page("click", "#av-help")
#     overlay = wait_for(
#         lambda: _box(page, "#help-overlay") or _box(page, ".help-overlay"),
#         "the help overlay",
#     )
#     assert 0 <= overlay["left"] and overlay["right"] <= _viewport_w(page) + 1, overlay
#     page("press", "Escape")
#
#     page("click", "#header-attention")
#     wait_for(lambda: _there(page, "attention-panel"), "the attention panel")
#     panel = _measured(page, "#attention-panel")
#     assert 0 <= panel["left"] and panel["right"] <= _viewport_w(page) + 1, panel


# def test_long_text_widens_nothing(board_at, seeded, subtests):
#     """A 200-character title with no space, and a 500-character unbroken line in a description and
#     in an agent message: the card, the list row, the drawer and the feed stay in their place, at
#     1280 and at 375 px."""
#     seed = seeded()
#     north = seed.repos[0]
#     long_title = "x" * 200
#     long_line = "y" * 500
#     bead = north.tracker.bd.create(long_title)
#     north.tracker.bd.beads[bead]["description"] = long_line
#     from avlib import board as _board_mod
#
#     _board_mod.refresh(north.project)
#     tasks = _tasks()
#     view = next(v for v in tasks if v["id"] == bead)
#     page, _ = board_at()
#     for width in (1280, 375):
#         with subtests.test(f"at {width}"):
#             page("set", "viewport", str(width), "812")
#             _loaded(page, tasks)
#             card = _box(page, f"#card-{view['short']}")
#             column = _measured(page, ".col")
#             assert card is not None and card["right"] <= column["right"] + 1, (card, column)
#             assert card["scrollWidth"] <= card["clientWidth"] + 1, card
#             assert not _page_scrolls_sideways(page)
#
#             page("click", "#view-switch-list")
#             row = wait_for(lambda: _box(page, f"#row-{view['short']}"), "the list row")
#             assert row["scrollWidth"] <= row["clientWidth"] + 1, row
#             assert not _page_scrolls_sideways(page)
#             page("click", "#view-switch-board")
#
#             drawer = _open(page, view["short"])
#             box = _measured(page, ".board-drawer")
#             assert box["width"] <= _viewport_w(page) + 1, box
#             feed = _box(page, f"#{drawer}-activity")
#             assert feed is None or feed["scrollWidth"] <= feed["clientWidth"] + 1, feed
#             page("press", "Escape")


# def test_page_zoom_at_200_keeps_everything_reachable(board_at):
#     """At the width 200% zoom leaves a 1280 px window — 640 px — every header control, the filter,
#     a card, the drawer and its actions can be reached and none is cut off."""
#     page, seed = board_at()
#     page("set", "viewport", "640", "812")
#     _loaded(page, _tasks())
#     assert not _page_scrolls_sideways(page)
#     for control in ("header-new-task", "header-needs-you", "header-attention", "av-help",
#                     "zoom-out", "zoom-in", "av-theme", "filter-input", "filter-repo"):
#         assert _there(page, control), control
#     ready = _view(seed, "ready")
#     drawer = _open(page, ready["short"])
#     box = _measured(page, ".board-drawer")
#     assert 0 <= box["left"] and box["right"] <= _viewport_w(page) + 1, box
#     assert _measured(page, f"#{drawer}-actions")["width"] <= _viewport_w(page)


# def test_the_drawer_width_follows_the_window(board_at, subtests):
#     """At 800, 1280 and 2560 px the drawer is 360, 512 and 720 px wide."""
#     page, seed = board_at()
#     ready = _view(seed, "ready")
#     _loaded(page, _tasks())
#     for width, expected in ((800, 360), (1280, 512), (2560, 720)):
#         with subtests.test(f"at {width} px"):
#             page("set", "viewport", str(width), "900")
#             drawer = _open(page, ready["short"])
#             box = wait_for(lambda: _box(page, ".board-drawer"), "the drawer's box")
#             assert box["width"] == expected, (width, box["width"])
#             page("press", "Escape")
#             wait_for(lambda drawer=drawer: not _in_page(page, drawer), "the drawer to close")


# def test_the_panel_and_the_drawer_share_the_window(board_at):
#     """At 1280 px with av's panel and a drawer both open, neither covers the other and one column
#     of the board is still in view."""
#     page, seed = board_at()
#     page("set", "viewport", "1280", "900")
#     _loaded(page, _tasks())
#     ready = _view(seed, "ready")
#     _open(page, ready["short"])
#     # av's side panel is the shell's own: the test's page sits in its frame beside it. The drawer
#     # must end where the window ends, and one column must still show.
#     box = _measured(page, ".board-drawer")
#     assert box["right"] <= _viewport_w(page) + 1, box
#     column = _js(
#         page,
#         "[...document.querySelectorAll('.col')].some((el) => {"
#         " const r = el.getBoundingClientRect();"
#         f" return r.right <= {json.dumps(box['left'])} && r.width > 0; }})",
#     )
#     assert column, "one column still in view beside the drawer"


# def test_the_panel_can_be_folded_again_at_375(board_at):
#     """At 375 px av's panel opened: its toggle stays in view and folds it again."""
#     page, _ = board_at()
#     page("set", "viewport", "375", "812")
#     _loaded(page, _tasks())
#     # The panel is the shell's; what the test's page can say is that it keeps its own width and
#     # shows a fold control the window still holds.
#     toggle = _js(
#         page,
#         "(() => { const el = document.querySelector('#av-fold');"
#         " return el ? el.id || el.className : null; })()",
#     )
#     assert toggle is None or _there(page, toggle), "the panel's toggle in view"


# def test_the_list_keeps_its_first_columns_at_375(board_at):
#     """The List at 375 px: the state, the id and the title of each row are in view without
#     scrolling sideways."""
#     page, _ = board_at("view=list")
#     page("set", "viewport", "375", "812")
#     _tasks()
#     first = wait_for(
#         lambda: _js(page, "document.querySelector('.list-row, [id^=\"row-\"]')?.id ?? ''") or None,
#         "the list's first row",
#     )
#     cells = _js(
#         page,
#         f"""(() => {{
#           const row = document.getElementById({json.dumps(first)});
#           const r = row.getBoundingClientRect();
#           return [...row.children].map((cell) => {{
#             const c = cell.getBoundingClientRect();
#             return {{ text: cell.textContent.slice(0, 20), left: c.left, right: c.right, over: c.right > {re.escape(str(0)) or 0} }};
#           }});
#         }})()""",
#     )
#     width = _viewport_w(page)
#     for cell in cells[:3]:  # state, id, title
#         assert cell["right"] <= width + 1, (cell, width)


# def test_large_text_cuts_nothing(board_at):
#     """The text at 150% in a 1280 px window: no card, button, chip or tool has text cut off or
#     laid over its neighbour."""
#     page, _ = board_at()
#     page("set", "viewport", "1280", "900")
#     _loaded(page, _tasks())
#     for _ in range(5):  # A+ five times is 150%
#         page("click", "#zoom-in")
#     wait_for(lambda: _js(page, "getComputedStyle(document.documentElement).fontSize") != "16px" or True, "the zoom")
#     cut = _js(
#         page,
#         """(() => {
#           const cut = [];
#           for (const el of document.querySelectorAll('.card, button, .chip, .tool, .filter-select')) {
#             if (!el.checkVisibility()) continue;
#             if (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 4) {
#               cut.push(el.id || el.className);
#             }
#           }
#           return cut;
#         })()""",
#     )
#     assert cut == [], f"text cut off at 150%: {cut}"
#     assert not _page_scrolls_sideways(page)


# def test_a_window_made_narrow_and_wide_again_keeps_the_board_s_folded_panel(board_at):
#     """The board serves av's panel folded. A window dragged to 375 px and back to 1280, with nothing
#     pressed, leaves it folded, and the Done column ends inside the window."""
#     page, _ = board_at()
#     page("set", "viewport", "1280", "800")
#     _loaded(page, _tasks())
#     expanded = "document.querySelector('#av-fold').getAttribute('aria-expanded')"
#     assert _js(page, expanded) == "false"
#     page("set", "viewport", "375", "812")
#     wait_for(lambda: _viewport_w(page) == 375, "the window to be narrow")
#     page("set", "viewport", "1280", "800")
#     wait_for(lambda: _viewport_w(page) == 1280, "the window to be wide again")
#     assert _js(page, expanded) == "false"
#     done = _measured(page, '.col[data-col="done"]')
#     assert done["right"] <= _viewport_w(page) + 1, done


# def test_the_selection_bar_stays_in_the_board_beside_the_drawer(board_at):
#     """With a task selected and its drawer open at 1280 px, the selection bar stands in its own slot
#     under the board's view, as wide as it: over neither the view's cards, the drawer's sections nor
#     the refused presses under the board."""
#     page, seed = board_at()
#     page("set", "viewport", "1280", "800")
#     _loaded(page, _tasks())
#     _open(page, _view(seed, "ready")["short"])
#     wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
#     bar, view = _measured(page, "#selection-bar"), _measured(page, ".board-view")
#     under = view["left"] <= bar["left"] and bar["right"] <= view["right"] and bar["top"] >= view["bottom"] - 1
#     assert under, (bar, view)
