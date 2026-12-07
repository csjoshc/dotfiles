"""The Edit toggle in the panel's head (`av/client/edit/views/toggle.js`), in a real Chrome: a press on it
turns Edit on and the shell's Comment off, and a press on Comment turns Edit off again. The presses are the
user's, on the two real toggles. In node, where a page with no doc can be made: the mount of the client
(`av/client/edit/main.js`) does nothing there, and throws nothing."""

import shutil

import pytest
from browser_support import comment_mode, until, wait_for
from controls_support import each_view
from ui_mount_test import CLIENT, node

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
    until(
        page, "document.querySelector('#av-edit') !== null", "the Edit toggle to stand in the panel's head", seconds=30
    )
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-disabled') !== 'true'",
        "the Edit toggle to take a press",
        seconds=30,
    )
    assert not editing(page)

    comment_mode(page)
    until(
        page,
        "document.querySelector('#av-pick')?.getAttribute('aria-pressed') === 'true'",
        "Comment to turn on",
        seconds=30,
    )

    page("click", "#av-edit")
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-pressed') === 'true'",
        "Edit to turn on",
        seconds=30,
    )
    until(
        page,
        "document.querySelector('#av-pick')?.getAttribute('aria-pressed') !== 'true'",
        "Comment to turn off as Edit turns on",
        seconds=30,
    )

    page("click", "#av-pick")
    until(
        page,
        "document.querySelector('#av-pick')?.getAttribute('aria-pressed') === 'true'",
        "Comment to turn on again",
        seconds=30,
    )
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-pressed') !== 'true'",
        "Edit to turn off as Comment turns on",
        seconds=30,
    )


def test_the_head_fits_both_toggles(doc, page, show, tmp_path):
    """With Edit beside Comment the status's words stand on one line — on a row of their own under
    the buttons when the row is too narrow — nothing clipped, no sideways scroll. A page that is
    not a doc holds no Edit toggle, and its head is the row it was."""
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the Edit toggle to stand in the panel's head")
    wait_for(lambda: page("get", "text", "#av-status")["text"] != "connecting…", "the status to say where the agent is")
    measure = """(() => {
      const head = document.querySelector("#av-head")
      const hb = head.getBoundingClientRect()
      const status = document.querySelector("#av-status")
      const one = parseFloat(getComputedStyle(status).lineHeight)
      return {
        statusLines: Math.round(status.getBoundingClientRect().height / one),
        buttonsOut: [...head.querySelectorAll("button")]
          .filter((b) => { const r = b.getBoundingClientRect(); return r.left < hb.left - 0.5 || r.right > hb.right + 0.5 })
          .map((b) => b.id),
        sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      }
    })()"""
    for view in each_view(page):
        seen = page("eval", measure)["result"]
        assert seen["statusLines"] == 1, f"{view}: the status stands on {seen['statusLines']} lines"
        assert seen["buttonsOut"] == [], f"{view}: buttons outside the head: {seen['buttonsOut']}"
        assert seen["sideways"] is False, f"{view}: the page scrolls sideways"

    # A page that is not a doc: the head holds no Edit toggle and measures as before — the status
    # keeps the buttons' row.
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text("<p>Sales by month</p>")
    page("open", show(site / "report.html"))
    rows = """(() => {
      const head = document.querySelector("#av-head")
      const status = head.querySelector("#av-status").getBoundingClientRect()
      const pick = head.querySelector("#av-pick").getBoundingClientRect()
      return [status.top < pick.bottom && status.bottom > pick.top, head.querySelector("#av-edit") === null]
    })()"""
    for view in each_view(page):
        same_row, no_edit = page("eval", rows)["result"]
        assert no_edit, f"{view}: a page that is not a doc has an Edit toggle"
        assert same_row, f"{view}: the status left the buttons' row"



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


# @needs_node
def test_a_page_with_no_doc_mounts_nothing_and_throws_nothing():
    # No source is asked for, no event of the shell is heard, the tab's storage is left alone and no
    # element is made: the client has nothing to edit there.
    assert node(NO_DOC, {"client": str(CLIENT)}) == []

