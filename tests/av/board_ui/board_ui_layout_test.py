"""The Board view's layout at a desktop's 1280x800, in a real Chrome driven by agent-browser: cards that
wrap their titles and keep their tags clear of them, columns that keep their width beside the drawer,
sticky column heads, epic lanes that fold, a selection bar and dimming only for a selection with a chain,
a summary that stays in its card's column, Done's one caption, the empty board's welcome, and the
refusal toast's width and colours. The seeded board and the page come from this directory's conftest.
"""

import pytest
from avlib import board
from board_ui_support import (
    box as _box,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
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
    wait_for(lambda: _js(page, "document.querySelector('[id$=\"col-todo\"]') !== null"), "the board")


def _open(page, short: str) -> None:
    """Click the task's card, which selects it and opens its drawer."""
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    wait_for(lambda: _in_page(page, f"drawer-{short}"), f"drawer-{short}")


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
    wait_for(lambda: _in_page(page, card), "the card")
    _open(page, _view(seed, "ready")["short"])
    wait_for(lambda: _js(page, f"document.getElementById('{card}-relation').textContent") != "", "the tag")

    title = _box(page, f"#{card} .card-title")
    line = float(_js(page, f"parseFloat(getComputedStyle(document.querySelector('#{card} .card-title')).lineHeight)"))
    assert 1.5 * line < title["height"] <= 2 * line + 1, (title, line)
    tag = _box(page, f"#{card}-relation")
    assert tag["top"] >= title["bottom"] - 1, (tag, title)
    assert tag["left"] >= title["left"] - 1, (tag, title)

    # The summary holds what the card cuts. The waiting card sorts after the ready ones.
    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    wait_for(lambda: _in_page(page, f"summary-{view['short']}"), "the summary")
    assert _js(page, f"document.querySelector('#summary-{view['short']} .summary-title').textContent") == long


@pytest.mark.board_smoke
def test_beside_the_drawer_each_column_keeps_its_width_and_the_board_scrolls(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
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
def _meta(page, short: str) -> dict:
    """What a card's row of marks says: each chip's class and text, in order."""
    return _js(
        page,
        f"[...document.querySelectorAll('#card-{short} .card-meta > *')]"
        ".filter((el) => el.textContent).map((el) => [el.className, el.textContent])",
    )
