"""Comments beside an open box, in a real Chrome: with a box open and Comment on, a selection
inside the box drafts no comment — its head is the doc's own tree, so the shell would take its
words for a passage did the box not stop the release — and a selection outside it opens the
comment box. The page is driven as a user drives it: the Edit toggle, a click on the block, the
Comment toggle, drags and a double-click."""

import json
import shutil

import pytest
from browser_support import about, box_is_open, click_at, comment_mode, drag, stays_closed, wait_for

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
    assert about(page) == "beta"
