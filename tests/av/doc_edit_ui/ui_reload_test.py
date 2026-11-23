"""A doc's editor across a reload of the page, in a real Chrome: with Edit on and a box open
holding typed text, the page's reload brings the mode and the box back on the same block with
the draft, and nothing of it reached the file. The page is driven as a user drives it: the Edit
toggle, a click on the block, real typing, a reload, and the file's own bytes on disk."""

import json
import shutil

import pytest
from browser_support import click_at, wait_for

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

# The paragraph of lines 6 and 7 holds this text; typing "Now " before its first word makes the
# draft below.
OLD = "Ship the `alpha` step first,\nthen the rest."
DRAFT = "Now " + OLD


def test_a_reload_brings_back_the_open_box_with_its_draft_and_the_mode(doc, page, on_disk, wait_for_rev):
    written = on_disk()
    # Edit on, and a click on "Ship" in the paragraph of lines 6 and 7: the box opens there with
    # the caret on the word, which stands once in the block's text, so typing goes at its start.
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to mount")
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")
    selector, word = json.dumps("[data-sourcepos='6:1-7:14']"), json.dumps("Ship")
    point = page("eval", f"{WORD_AT}({selector}, {word})")["result"]
    assert point, "the word Ship was not found in the paragraph of lines 6 and 7"
    click_at(page, point)
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to open")
    page("keyboard", "type", "Now ")
    assert page("get", "value", "#av-edit-field")["value"] == DRAFT

    page("reload")
    wait_for_rev()
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 1, "the box to return after the reload")
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to show")

    assert page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true"
    assert page("get", "attr", "#av-edit-field", "aria-label")["value"] == "Source of lines 6-7 of plan.md"
    assert page("get", "value", "#av-edit-field")["value"] == DRAFT
    assert on_disk() == written
