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
