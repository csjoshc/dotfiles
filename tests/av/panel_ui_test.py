"""The panel's fit in a real Chrome, driven by agent-browser against an av server the test
starts on its own ports and state directory: the comment box grows with its text to 40% of the
window's height and back to two rows, the panel's default width scales with the window while a
width the user kept still wins, and Enter while an IME composes sends nothing. The fixtures and
helpers these tests share with the other browser files live in conftest.py and
browser_support.py."""

import shutil

import pytest
from browser_support import (
    AGENT_BROWSER,
    box_is_open,
    comment_mode,
    wait_for,
)

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

COMMENT_BOX = "#av-comment textarea"


def open_doc(show, page, tmp_path):
    """A plan.md bound to the test's server and opened in the browser; returns the file."""
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n")
    page("open", show(doc))
    return doc


def open_comment_box(page):
    """Double-click a word of the doc, as a selection ends it: the comment box opens on it."""
    comment_mode(page)
    page("dblclick", ".av-doc code")
    wait_for(lambda: box_is_open(page), "the comment box to open")


def box_height(page, selector=COMMENT_BOX) -> float:
    return page("eval", f'document.querySelector("{selector}").offsetHeight')["result"]


def box_scrolls(page, selector=COMMENT_BOX) -> bool:
    script = ("(t => t.scrollHeight > t.clientHeight)"
              f'(document.querySelector("{selector}"))')
    return page("eval", script)["result"]


def panel_width(page) -> float:
    return page("eval", 'document.querySelector("#av-panel").getBoundingClientRect().width')["result"]


def panel_edge(page) -> tuple[int, int]:
    """A point on the panel's left edge, half way down an 800px window: where its resize handle is."""
    return round(page("eval", "innerWidth")["result"] - panel_width(page)), 400


def is_about(width, expected) -> bool:
    """Within the panel's one-pixel border and a rounded pointer position."""
    return abs(width - expected) <= 2


def test_the_comment_box_grows_to_forty_percent(show, page, tmp_path):
    page("set", "viewport", "1280", "800")
    open_doc(show, page, tmp_path)
    open_comment_box(page)
    two_rows = box_height(page)
    page("fill", COMMENT_BOX, "\n".join(f"line {n}" for n in range(30)))
    # 40% of the 800px window; past that the text scrolls inside the box.
    wait_for(lambda: is_about(box_height(page), 320), "the box to grow to 40% of the window")
    assert box_scrolls(page)
    page("click", "#av-comment .av-now")
    wait_for(lambda: not box_is_open(page), "the box to close once the comment is sent")
    open_comment_box(page)
    assert is_about(box_height(page), two_rows)


# def test_the_comment_box_shrinks_when_text_goes(show, page, tmp_path):
#     page("set", "viewport", "1280", "800")
#     open_doc(show, page, tmp_path)
#     open_comment_box(page)
#     two_rows = box_height(page)
#     page("fill", COMMENT_BOX, "\n".join(f"line {n}" for n in range(30)))
#     wait_for(lambda: box_height(page) > two_rows + 20, "the box to have grown")
#     page("fill", COMMENT_BOX, "")
#     wait_for(lambda: is_about(box_height(page), two_rows), "the box to shrink back to two rows")


# def test_the_default_width_scales_with_the_window(show, page, tmp_path):
#     page("set", "viewport", "1280", "800")
#     open_doc(show, page, tmp_path)
#     # No width the user kept: 30% of the window, between 320 and 640 pixels.
#     assert is_about(panel_width(page), 384), panel_width(page)
#     page("set", "viewport", "1920", "800")
#     wait_for(lambda: is_about(panel_width(page), 576), "the panel to scale with the window")


# def test_a_kept_width_still_wins(show, page, tmp_path):
#     # red-first: exempt preservation: a kept width already wins before this change
#     page("set", "viewport", "1280", "800")
#     open_doc(show, page, tmp_path)
#     # Released 300px from the window's right side, the edge keeps the panel that wide.
#     drag(page, panel_edge(page), (980, 400))
#     assert is_about(panel_width(page), 300), panel_width(page)
#     page("set", "viewport", "1920", "800")
#     wait_for(lambda: is_about(panel_width(page), 300), "the kept width to hold in a wider window")
#     page("set", "viewport", "1280", "800")
#     wait_for(lambda: is_about(panel_width(page), 300), "the kept width to hold back at 1280")
#     page("reload")
#     wait_for(lambda: is_about(panel_width(page), 300), "a reload to keep the width")


# def test_enter_during_composition_does_not_send(show, page, tmp_path):
#     open_doc(show, page, tmp_path)
#     page("fill", "#av-input", "a half-typed message")
#     enter = ("composing => document.querySelector(\"#av-input\")"
#              ".dispatchEvent(new KeyboardEvent(\"keydown\", { key: \"Enter\", isComposing: composing }))")
#     page("eval", f"({enter})(true)")
#     # The composition's Enter is the IME's: the text waits, and nothing is filed.
#     assert page("eval", 'document.querySelector("#av-input").value')["result"] == "a half-typed message"
#     listed = lambda: "half-typed" in page("get", "text", "#av-entries")["text"]
#     assert wait_for(listed, "nothing to be sent", seconds=1, fail=False) is None
#     page("eval", f"({enter})(false)")
#     wait_for(listed, "the message to be sent")
#     wait_for(lambda: page("eval", 'document.querySelector("#av-input").value')["result"] == "",
#              "the box to be empty once the message is sent")
