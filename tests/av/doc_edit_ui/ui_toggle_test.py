"""The Edit toggle in the panel's head (`av/client/edit/views/toggle.js`), in a real Chrome: a press on it
turns Edit on and the shell's Comment off, and a press on Comment turns Edit off again. The presses are the
user's, on the two real toggles. In node, where a page with no doc can be made: the mount of the client
(`av/client/edit/main.js`) does nothing there, and throws nothing."""

import shutil

import pytest
from browser_test import comment_mode, picking, wait_for
from ui_mount_test import CLIENT, needs_node, node

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]


def editing(page) -> bool:
    """Whether the panel's Edit toggle shows on."""
    return page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true"


def test_the_edit_and_comment_toggles_switch_each_other_off(doc, page):
    # The client is a module script, so its toggle is in the page a moment after the doc, and it takes a
    # press once the client holds the file.
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to stand in the panel's head")
    wait_for(
        lambda: page("get", "attr", "#av-edit", "aria-disabled")["value"] != "true",
        "the Edit toggle to take a press",
    )
    assert not editing(page)

    comment_mode(page)
    wait_for(lambda: picking(page), "Comment to turn on")

    page("click", "#av-edit")
    wait_for(lambda: editing(page), "Edit to turn on")
    wait_for(lambda: not picking(page), "Comment to turn off as Edit turns on")

    page("click", "#av-pick")
    wait_for(lambda: picking(page), "Comment to turn on again")
    wait_for(lambda: not editing(page), "Edit to turn off as Comment turns on")


# A page whose document holds no doc: every question is answered with nothing, and whatever the client
# then does to the page is kept, by what it did.
NO_DOC = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const given = JSON.parse(readFileSync(0, "utf8"));
const did = [];
globalThis.document = {
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: (type) => did.push(`hears ${type}`),
  dispatchEvent: (event) => did.push(`sends ${event.type}`),
  createElement: (tag) => did.push(`makes a ${tag}`),
};
globalThis.sessionStorage = {
  getItem: (key) => (did.push(`reads ${key}`), null),
  setItem: (key) => did.push(`writes ${key}`),
};
globalThis.fetch = (url) => (did.push(`asks for ${url}`), new Promise(() => {}));

await import(pathToFileURL(`${given.client}/edit/main.js`).href);
console.log(JSON.stringify(did));
"""


@needs_node
def test_a_page_with_no_doc_mounts_nothing_and_throws_nothing():
    # No source is asked for, no event of the shell is heard, the tab's storage is left alone and no
    # element is made: the client has nothing to edit there.
    assert node(NO_DOC, {"client": str(CLIENT)}) == []
