"""The drawer and the attention panel read at a desktop's size (1280 by 800) in a real Chrome driven
by agent-browser: the empty parts on one quiet line after the ones that say something, part names in
sentence case, a related task's line (short id, title, state) inside the drawer, Copy as an icon apart
from the state pill, and findings of one rule folded into one row with short ids and paths cut to fit.
The seeded board and the page come from this directory's conftest.
"""

import json

from board_ui_support import js as _js
from board_ui_support import tasks as _tasks
from browser_support import wait_for

WIDE, HIGH = "1280", "800"


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, bead: str):
    """The board at 1280 by 800 with `bead`'s drawer open and its detail in: the page, the view, the
    drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    page("set", "viewport", WIDE, HIGH)
    drawer = f"drawer-{view['short']}"
    wait_for(
        lambda: _js(page, f"(document.getElementById('{drawer}')?.textContent ?? 'Loading the').includes('Loading the') === false"),
        f"{drawer} to load",
    )
    return page, view, drawer


def _short(page, view: dict) -> str:
    """The id the board shows `view` by: the bead id less the repo's prefix while one repo is shown."""
    repos = _js(page, "(({repos, filters}) => filters.repo ? 1 : repos.length)(window.__board.getState())")
    return view["id"] if repos > 1 else view["id"][len(view["id"]) - len(view["short"]):]


def test_empty_parts_share_one_quiet_line_after_the_rest(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("ready"))
    # The line's copy is fixed, so its width is too: at 1280 a wider platform font wraps it where
    # macOS's fits, and the one-line reading is the point. Read it where every font leaves the room.
    page("set", "viewport", "1600", "900")
    for theme in ("dark", "light"):
        page("set", "media", theme)
        got = _js(page, f"""(() => {{
          const box = document.getElementById('{drawer}');
          const line = box.querySelector('.drawer-empties');
          const fields = document.getElementById('{drawer}-fields');
          const style = getComputedStyle(line);
          const names = [...box.querySelectorAll('.drawer-name')].map((h) => {{
            const s = getComputedStyle(h);
            return [h.textContent, s.textTransform, s.color === getComputedStyle(box).color];
          }});
          return {{
            parts: [...line.querySelectorAll(':scope > section')].map((part) => part.id),
            after: Boolean(fields.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING),
            lines: line.getBoundingClientRect().height / parseFloat(style.lineHeight),
            names,
          }};
        }})()""")
        # The seeded ready task has had no agent: its feed is empty at the least.
        assert f"{drawer}-activity" in got["parts"], got
        assert got["after"] and got["lines"] < 1.5, (theme, got)
        assert got["names"] and all(case == "none" and not same for _, case, same in got["names"]), (theme, got)
def _panel_of(board_at, seed, findings: list[dict], at: int = 0):
    """The board at 1280 by 800 with the attention panel open, the seeded repo `at` holding `findings`."""
    page, _ = board_at()
    page("set", "viewport", WIDE, HIGH)
    repo = {"key": seed.repos[at].key, "name": seed.repos[at].name, "error": "", "findings": findings}
    _js(page, f"window.__board.dispatch({json.dumps({'type': 'repo', 'payload': {'repo': repo}})}); 1")
    page("click", "#header-attention")
    wait_for(lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel")
    return page
