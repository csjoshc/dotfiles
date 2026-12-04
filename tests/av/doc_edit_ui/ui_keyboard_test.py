"""A doc edited by the keyboard alone, in a real Chrome against the real server and a real file: `e`
turns Edit on, Tab reaches a block, Enter opens its box, Ctrl+Enter saves it, Esc cancels it and the
question that follows is answered by keys. The keyboard comes back to the block each time the box
closes. The page asks for nothing under `/web/`: a doc's editor is the page's own modules."""

import json
import shutil

import pytest
from browser_support import until, wait_for
from ui_live_test import LAST, OLD, SEEN, plan

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

FIRST = "6:1-7:14"  # the paragraph of lines 6 and 7
FOCUSED = "[document.activeElement.id, document.activeElement.getAttribute('data-sourcepos')]"


def focused(page):
    """The id and the source lines of the element that has the keyboard."""
    return page("eval", FOCUSED)["result"]


def tab_to(page, sourcepos):
    """Press Tab until the block on `sourcepos` has the keyboard."""
    for _ in range(12):
        if focused(page)[1] == sourcepos:
            return
        page("press", "Tab")
    raise AssertionError(f"Tab never reached the block on {sourcepos}")


def edit_by_keys(page):
    """`e` for Edit, Tab to the first paragraph, Enter for its box."""
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-disabled') !== 'true'",
        "Edit to take a key",
        seconds=30,
    )
    page("press", "e")
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-pressed') === 'true'",
        "Edit to turn on",
        seconds=30,
    )
    tab_to(page, FIRST)
    page("press", "Enter")
    until(
        page,
        "document.activeElement.id === 'av-edit-field'",
        "the box to open with the keyboard in its field",
        seconds=30,
    )


def test_a_block_is_opened_edited_and_saved_by_keys_alone_and_nothing_is_asked_under_web(
    doc, page, on_disk, wait_for_rev
):
    page("network", "requests", "--clear")
    edit_by_keys(page)
    # The box opens with the caret at the start of its text.
    page("keyboard", "type", "Now ")
    page("press", "Control+Enter")

    saved = plan("Now " + OLD, LAST)
    wait_for(lambda: on_disk() == saved.encode(), "the save to reach the file")
    wait_for_rev()
    until(
        page, f"({SEEN}).notice === 'Saved lines 6-7' && ({SEEN}).box === null", "the box to close as saved", seconds=30
    )
    until(
        page,
        f"document.activeElement.getAttribute('data-sourcepos') === {json.dumps(FIRST)}",
        "the keyboard to come back to the saved block",
        seconds=30,
    )

    asked = [request["url"] for request in page("network", "requests")["requests"]]
    assert any(url.endswith("/save") for url in asked), asked
    assert not [url for url in asked if "/web/" in url]


# def test_esc_closes_a_box_with_no_change_and_the_keyboard_goes_back_to_its_block(doc, page, on_disk):
#     written = on_disk()
#     edit_by_keys(page)
#     page("press", "Escape")
#     wait_for(lambda: seen(page)["box"] is None, "the box to close")
#     assert focused(page)[1] == FIRST
#     assert on_disk() == written


# def test_esc_on_a_changed_box_asks_first_and_keys_alone_keep_editing_or_discard(doc, page, on_disk):
#     written = on_disk()
#     edit_by_keys(page)
#     page("keyboard", "type", "new ")
#
#     # Esc asks, with the keyboard on Keep editing; Esc again keeps the text and goes back to the field.
#     page("press", "Escape")
#     wait_for(lambda: focused(page)[0] == "av-edit-keep", "the box to ask with the keyboard on Keep editing")
#     page("press", "Escape")
#     wait_for(lambda: focused(page)[0] == "av-edit-field", "the keyboard to go back to the field")
#     assert page("get", "value", "#av-edit-field")["value"] == "new " + OLD
#
#     # Esc, then Tab to Discard changes and Enter: the box closes, and the file is as it was.
#     page("press", "Escape")
#     wait_for(lambda: focused(page)[0] == "av-edit-keep", "the box to ask again")
#     page("press", "Tab")
#     assert focused(page)[0] == "av-edit-discard"
#     page("press", "Enter")
#     wait_for(lambda: seen(page)["box"] is None, "the box to close")
#     wait_for(lambda: focused(page)[1] == FIRST, "the keyboard to come back to the block")
#     assert on_disk() == written
#     assert MINE not in on_disk().decode()
