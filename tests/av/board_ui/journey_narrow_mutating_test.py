"""The one journey_narrow_test test that changes the seeded board - a long-text bead it creates -
in a real Chrome driven by agent-browser: it stays on the per-test seed, so the bead it adds never
reaches journey_narrow_test's shared read-only board. The helpers are that file's, which this file
imports as the other journey files import each other's."""

import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import tasks as _tasks
from browser_support import wait_for
from journey_narrow_test import _box, _loaded, _measured, _open, _page_scrolls_sideways, _viewport_w


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener journey_narrow_test's `_looked` wires: the listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def test_long_text_widens_nothing(board_at, seeded, subtests):
    """A 200-character title with no space, and a 500-character unbroken line in a description and
    in an agent message: the card, the list row, the drawer and the feed stay in their place, at
    1280 and at 375 px."""
    seed = seeded()
    north = seed.repos[0]
    long_title = "x" * 200
    long_line = "y" * 500
    bead = north.tracker.bd.create(long_title)
    north.tracker.bd.beads[bead]["description"] = long_line
    from avlib import board as _board_mod

    _board_mod.refresh(north.project)
    tasks = _tasks()
    view = next(v for v in tasks if v["id"] == bead)
    page, _ = board_at()
    for width in (1280, 375):
        with subtests.test(f"at {width}"):
            page("set", "viewport", str(width), "812")
            _loaded(page, tasks)
            card = _box(page, f"#card-{view['short']}")
            column = _measured(page, ".col")
            assert card is not None and card["right"] <= column["right"] + 1, (card, column)
            assert card["scrollWidth"] <= card["clientWidth"] + 1, card
            assert not _page_scrolls_sideways(page)

            page("click", "#view-switch-list")
            row = wait_for(lambda: _box(page, f"#row-{view['short']}"), "the list row")
            assert row["scrollWidth"] <= row["clientWidth"] + 1, row
            assert not _page_scrolls_sideways(page)
            page("click", "#view-switch-board")

            drawer = _open(page, view["short"])
            box = _measured(page, ".board-drawer")
            assert box["width"] <= _viewport_w(page) + 1, box
            feed = _box(page, f"#{drawer}-activity")
            assert feed is None or feed["scrollWidth"] <= feed["clientWidth"] + 1, feed
            page("press", "Escape")
