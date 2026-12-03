"""The drawer's look at a desktop's size (1280 by 800) in a real Chrome driven by agent-browser: its
action bar (no marks beside the buttons, a tip that waits for the focus and goes at Esc, Cancel on a
line of its own), its fields (plain values, links only where a press opens something, a worktree's path
on one line), the brief that folds, the reason no agent can start shown whole, and the filter's menus.
The seeded board and the page come from this directory's conftest.
"""


from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for

WIDE, HIGH = "1280", "800"


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, bead: str):
    """The board at 1280 by 800 with `bead`'s drawer open: the page, the task's view, the drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    page("set", "viewport", WIDE, HIGH)
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return page, view, drawer


# Each button of the bar and the row it sits in, by its top: a row is the buttons that share one.
ROWS = """(() => {
  const rows = {};
  for (const el of document.querySelectorAll('#BAR .action-line:not(.action-undoes) .action-button')) {
    const top = Math.round(el.getBoundingClientRect().top);
    (rows[top] ??= []).push(el.id);
  }
  return Object.values(rows);
})()"""


def test_the_bar_marks_nothing_beside_its_buttons_and_each_is_large_enough(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions .action-info').length") == 0
    small = _js(page, f"""[...document.querySelectorAll('#{drawer}-actions button, #{drawer}-head button')]
      .map((el) => [el.id || el.className, el.getBoundingClientRect()])
      .filter(([, r]) => r.width < 24 || r.height < 24).map(([name]) => name)""")
    assert small == []
OPTION_INKS = """[...document.querySelectorAll('.filter-option')].map((el) => {
  let ground = el, bg = 'rgba(0, 0, 0, 0)';
  while (ground && (bg = getComputedStyle(ground).backgroundColor) === 'rgba(0, 0, 0, 0)') ground = ground.parentElement;
  return [el.textContent, el.hasAttribute('data-highlighted'), el.hasAttribute('data-selected'),
          getComputedStyle(el).color, bg, el.getBoundingClientRect().height];
})"""


def _highlighted(page) -> list | None:
    """The open menu's options once one of them is highlighted, else None."""
    options = _js(page, OPTION_INKS)
    return options if any(lit for _, lit, *_ in options) else None
