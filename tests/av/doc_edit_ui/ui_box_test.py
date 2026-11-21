"""The box a block is edited in (`av/client/edit/views/box.js`), in a real Chrome: a box open on a
block takes new text in its field and saves it with the keyboard, and then exactly its lines of the
file hold the new text and the doc shows it with no page load. The page is put where a click on the
block with Edit on leaves it through the client's own session storage and a reload, so the test
needs neither the Edit toggle nor the click."""

import json
import shutil
import urllib.parse

import pytest
from browser_test import wait_for

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# Lines 6 and 7 of the doc as it is written, and what the box's field is given in their place.
OLD = "Ship the `alpha` step first,\nthen the rest."
NEW = "Ship the `gamma` step first,\nthen all the rest."
# The doc after the save: exactly those two lines are other text.
SAVED = b"---\ntitle: plan\n---\n# Plan\n\nShip the `gamma` step first,\nthen all the rest.\n\nThen review the **beta** step.\n"


def test_a_saved_block_changes_those_lines_of_the_file_and_the_doc_shows_the_new_text(doc, page, on_disk, wait_for_rev):
    written = on_disk()
    # What the client keeps for a page with Edit on and a box open, unchanged, on lines 6 and 7.
    signed = urllib.parse.urlsplit(page("get", "url")["url"]).path.split("/")[2]
    box = {"lines": "6-7", "was": OLD, "draft": OLD, "phase": "open", "from": None, "said": None, "disk": None}
    kept = json.dumps({"mode": {"name": "edit"}, "block": box})
    page("eval", f"(() => {{ sessionStorage.setItem({json.dumps('av-edit:' + signed)}, {json.dumps(kept)}); return true }})()")
    page("reload")
    wait_for_rev()
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 1, "the box to return after the reload")
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to show")
    wait_for(lambda: page("get", "value", "#av-edit-field")["value"] == OLD, "the box's field to hold lines 6 and 7")
    # A page load would lose this: a draw of the doc keeps it.
    page("eval", "(() => { window.sameLoad = true; return true })()")

    page("fill", "#av-edit-field", NEW)
    page("press", "Control+Enter")

    wait_for(lambda: on_disk() != written, "the save to reach the file")
    wait_for_rev()
    assert on_disk() == SAVED
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 0, "the box to close once its lines are saved")
    shown = page("get", "text", ".av-doc")["text"]
    assert "gamma" in shown
    assert "then all the rest." in shown
    assert "alpha" not in shown
    assert page("eval", "window.sameLoad")["result"] is True
