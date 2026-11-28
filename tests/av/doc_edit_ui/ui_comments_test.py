"""Comments beside an open box, in a real Chrome: with a box open and Comment on, a selection
inside the box drafts no comment — its head is the doc's own tree, so the shell would take its
words for a passage did the box not stop the release — and a selection outside it opens the
comment box. The page is driven as a user drives it: the Edit toggle, a click on the block, the
Comment toggle, drags and a double-click."""

import json
import shutil

import pytest
from browser_support import (
    about,
    add_comment,
    box_is_open,
    click_at,
    comment_mode,
    comment_on,
    drafts,
    drag,
    stays_closed,
    wait_for,
)
from ui_live_test import (
    LAST,
    MINE,
    box,
    change_the_first_paragraph,
    edit_on,
    let_go,
    plan,
    save_and_hold,
    seen,
    watch_saves,
)

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# The middle of `word` where it stands in the element `selector` names, as a point of the window.
WORD_AT = """((selector, word) => {
  const walk = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT)
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const at = node.data.indexOf(word)
    if (at === -1) continue
    const range = document.createRange()
    range.setStart(node, at)
    range.setEnd(node, at + word.length)
    const box = range.getBoundingClientRect()
    return [box.left + box.width / 2, box.top + box.height / 2]
  }
  return null
})"""

# The paragraph of lines 6 and 7 the box opens on, and what its field then holds.
OLD = "Ship the `alpha` step first,\nthen the rest."


def test_a_selection_inside_the_open_box_drafts_no_comment_and_one_outside_does(doc, page):
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to mount")
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")
    selector, word = json.dumps("[data-sourcepos='6:1-7:14']"), json.dumps("Ship")
    point = page("eval", f"{WORD_AT}({selector}, {word})")["result"]
    assert point, "the word Ship was not found in the paragraph of lines 6 and 7"
    click_at(page, point)
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to open")
    page.shot("box-open")

    # Comment on: Edit turns off with it, and the open box stays.
    comment_mode(page)
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "false", "Edit to turn off")
    assert page("is", "visible", "#av-edit-box")["visible"]

    # A drag across the words of the box's head: they are text of the doc's own tree, so the
    # shell would take them for a passage if the box did not stop the release.
    head = page("get", "box", "#av-edit-box .be-head")
    middle = head["y"] + head["height"] / 2
    drag(page, (head["x"] + 2, middle), (head["x"] + head["width"] - 2, middle))
    assert stays_closed(page), "a selection in the box's head opened the comment box"

    # A selection in the box's field is the field's own, and drafts no comment either.
    page("dblclick", "#av-edit-field")
    assert stays_closed(page), "a selection in the box's field opened the comment box"

    # A word outside the box: the one in strong of the paragraph of line 9, a drag across it as a
    # user selects a word. (A double-click would do, but the driver's dblclick never clears the
    # selection the drag inside the box left, so the stale passage is what the shell would read.)
    strong = page("get", "box", ".av-doc strong")
    across = strong["y"] + strong["height"] / 2
    drag(page, (strong["x"], across), (strong["x"] + strong["width"], across))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.shot("comment-box")
    assert about(page) == "beta"

    # The box is still open, its text untouched.
    assert page("is", "visible", "#av-edit-box")["visible"]
    assert page("get", "value", "#av-edit-field")["value"] == OLD


def test_a_drag_from_the_box_head_into_the_doc_drafts_no_comment(doc, page):
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to mount")
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")
    page("click", ".av-doc p code")
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to open")
    page.shot("box-open")
    comment_mode(page)

    # The drag starts on the words of the box's head and is let go on a word of the doc below the
    # box: the selection holds the box's own words, so the release is the box's and drafts nothing.
    head = page("get", "box", "#av-edit-box .be-head")
    strong = page("get", "box", ".av-doc strong")
    drag(page, (head["x"] + 2, head["y"] + head["height"] / 2), (strong["x"] + strong["width"], strong["y"] + strong["height"] / 2))
    assert stays_closed(page), "a drag from the box's head into the doc opened the comment box"

    # A selection of the doc alone, after that, is still a comment.
    page("click", ".av-doc h1")
    drag(page, (strong["x"], strong["y"] + strong["height"] / 2), (strong["x"] + strong["width"], strong["y"] + strong["height"] / 2))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.shot("comment-box")
    assert about(page) == "beta"



# The marks the shell draws over the doc that show, each as its box in the window.
MARKS = """[...document.querySelectorAll(".av-marks .av-mark")].filter((mark) => mark.checkVisibility())
  .map((mark) => { const r = mark.getBoundingClientRect(); return [r.left, r.top, r.width, r.height] })"""


def test_a_comment_drafted_while_a_save_is_on_its_way_stays_drafted_after_it_lands(doc, page, on_disk, wait_for_rev):
    watch_saves(page, "leave")
    edit_on(page)
    change_the_first_paragraph(page)
    save_and_hold(page)

    # While the save is on its way, a comment on the word in strong of the last paragraph.
    comment_mode(page)
    strong = page("get", "box", ".av-doc strong")
    across = strong["y"] + strong["height"] / 2
    drag(page, (strong["x"], across), (strong["x"] + strong["width"], across))
    add_comment(page, "who reviews?")
    wait_for(lambda: len(drafts(page)) == 1, "the comment to be drafted")
    wait_for(lambda: len(page("eval", MARKS)["result"]) == 1, "the draft's mark to show")
    page.shot("comment-drafted")

    # The save lands and the shell draws the doc again: the draft is still listed. (Its mark goes
    # with the old render, as it does at any draw of the doc: shell.js says so where it draws.)
    let_go(page, "leave")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    wait_for_rev()
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
    page.shot("saved")
    [listed] = drafts(page)
    assert '"beta"' in listed and "who reviews?" in listed


def draft_on_the_first_paragraph(page):
    """Draft a comment on the word in code of the paragraph of lines 6 and 7, and see its mark."""
    comment_mode(page)
    comment_on(page, ".av-doc p code", "which step?")
    wait_for(lambda: len(drafts(page)) == 1, "the comment to be drafted")
    wait_for(lambda: len(page("eval", MARKS)["result"]) == 1, "the draft's mark to show")
    page.shot("comment-drafted")


def test_a_comment_on_a_block_stays_drafted_through_a_box_on_that_block_and_its_save(doc, page, on_disk, wait_for_rev):
    draft_on_the_first_paragraph(page)
    # Edit on, which turns Comment off, and the box opens on the block the comment is about.
    edit_on(page)
    change_the_first_paragraph(page)
    page("press", "Control+Enter")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    wait_for_rev()
    wait_for(lambda: box(page) == {}, "the box to close")
    [listed] = drafts(page)
    assert '"alpha"' in listed and "which step?" in listed


@pytest.mark.xfail(
    strict=True,
    reason="the shell redraws marks on a draw, a scroll or a resize of the doc's root alone; a box "
    "opening inside a root whose size stays leaves the mark where the hidden block was",
)
def test_no_mark_of_the_block_an_open_box_hides_is_left_over_the_box(doc, page):
    draft_on_the_first_paragraph(page)
    edit_on(page)
    change_the_first_paragraph(page)
    held = page("get", "box", "#av-edit-box")
    for left, top, width, height in page("eval", MARKS)["result"]:
        inside = held["x"] <= left + width / 2 <= held["x"] + held["width"]
        inside = inside and held["y"] <= top + height / 2 <= held["y"] + held["height"]
        assert not inside, "the mark of a hidden block shows over the box"
