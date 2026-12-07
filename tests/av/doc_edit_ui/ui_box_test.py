"""The box a block is edited in (`av/client/edit/views/box.js`), in a real Chrome: a box open on a
block takes new text in its field and saves it with the keyboard, and then exactly its lines of the
file hold the new text and the doc shows it with no page load; a draw of the doc in the middle
of typing never takes the field out of the page, so the browser's own undo still works after it;
and right after such a draw a comment's mark on an element the box stands in is where that element is.
The page is put where a click on the block with Edit on leaves it through the client's own session
storage and a reload, so the tests need neither the Edit toggle nor the click."""

import base64
import json
import os
import platform
import shutil
import socket
import urllib.parse

import fixture_upstream
import pytest
from browser_support import add_comment, click_at, comment_mode, until, visible, wait_for
from controls_support import each_view, readable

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


def open_box(page, wait_for_rev, lines, was):
    """Leave the page with Edit on and a box open, unchanged, on `lines` of the doc, which hold `was`."""
    # What the client keeps for such a page.
    signed = urllib.parse.urlsplit(page("get", "url")["url"]).path.split("/")[2]
    box = {"lines": lines, "was": was, "draft": was, "phase": "open", "from": None, "said": None, "disk": None}
    kept = json.dumps({"mode": {"name": "edit"}, "block": box})
    page(
        "eval",
        f"(() => {{ sessionStorage.setItem({json.dumps('av-edit:' + signed)}, {json.dumps(kept)}); return true }})()",
    )
    page("reload")
    wait_for_rev()
    until(page, "document.querySelector('#av-edit-box') !== null", "the box to return after the reload", seconds=30)
    visible(page, "#av-edit-box", "the box to show")
    until(
        page,
        f"document.querySelector('#av-edit-field')?.value === {json.dumps(was)}",
        f"the box's field to hold lines {lines}",
        seconds=30,
    )


def test_the_editor_link_is_readable_on_its_own_background(doc, page, wait_for_rev):
    open_box(page, wait_for_rev, "6-7", OLD)
    for view in each_view(page):
        readable(page, "#av-edit-box-link", view)


def test_a_saved_block_changes_those_lines_of_the_file_and_the_doc_shows_the_new_text(doc, page, on_disk, wait_for_rev):
    written = on_disk()
    open_box(page, wait_for_rev, "6-7", OLD)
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



# The page keeps the field it has now, and counts each time the field, or an element it stands in,
# is taken out of an element of the document: a field that only leaves and comes back is counted.
# It keeps the markup of the shell's last draw and the path of each POST it makes as well.
WATCH = """(() => {
  window.field = document.querySelector("#av-edit-field")
  window.fieldLeft = 0
  new MutationObserver((records) => {
    for (const record of records) {
      for (const node of record.removedNodes) if (node.contains(window.field)) window.fieldLeft += 1
    }
  }).observe(document, { childList: true, subtree: true })
  document.addEventListener("av:doc", (e) => { window.drawn = e.detail.html })
  window.posts = []
  const plain = window.fetch
  window.fetch = (url, options) => {
    if (options?.method === "POST") window.posts.push(new URL(url, location.href).pathname.split("/").at(-1))
    return plain(url, options)
  }
  return true
})()"""

# What a user would see of the field, and where its box stands: the lines of the block after it,
# and whether that block is hidden behind the box. `plain` is whether the doc, but for the box and
# the hiding of that block, holds what the shell's last draw leaves in a doc with no box.
FIELD = """(() => {
  const field = window.field
  const root = document.querySelector(".av-doc")
  const next = document.querySelector("#av-edit-box")?.nextElementSibling ?? null
  const shown = root.cloneNode(true)
  shown.querySelector("#av-edit-box")?.remove()
  for (const block of shown.querySelectorAll(".editing, [tabindex], [aria-describedby]")) {
    block.classList.remove("editing")
    if (block.getAttribute("class") === "") block.removeAttribute("class")
    block.removeAttribute("tabindex")
    block.removeAttribute("aria-describedby")
  }
  const plain = root.cloneNode(false)
  plain.innerHTML = window.drawn ?? ""
  return {
    same: document.querySelector("#av-edit-field") === field && field.isConnected,
    left: window.fieldLeft,
    value: field.value,
    caret: [field.selectionStart, field.selectionEnd, field.selectionDirection],
    focused: document.activeElement === field,
    before: next && [next.getAttribute("data-sourcepos"), next.classList.contains("editing")],
    plain: shown.innerHTML === plain.innerHTML,
  }
})()"""


def field(page):
    return page("eval", FIELD)["result"]


def chord(page, command):
    """Press the platform's chord for `command`, "undo" or "redo", in the test's page: Cmd+Z and
    Cmd+Shift+Z on a Mac, Ctrl+Z and Ctrl+Shift+Z elsewhere. agent-browser's `press` sends those keys
    too, but Chrome on a Mac acts on a chord of the Edit menu only when the key press names its
    command, as the system does for a key of the keyboard, and `press` has no way to name one. So
    the key goes to Chrome's DevTools endpoint: a real key press of the page, heard by its
    listeners, whose default is the browser's own undo."""
    mac = platform.system() == "Darwin"
    shift = command == "redo"
    key = {
        "modifiers": (4 if mac else 2) | (8 if shift else 0),
        "key": "Z" if shift else "z",
        "code": "KeyZ",
        "windowsVirtualKeyCode": 90,
    }
    address = urllib.parse.urlparse(page("get", "cdp-url")["cdpUrl"])
    url = page("get", "url")["url"]
    with socket.create_connection((address.hostname, address.port), timeout=20) as conn:
        hello = base64.b64encode(os.urandom(16)).decode()
        conn.sendall(
            (
                f"GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {hello}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        stream = conn.makefile("rb")
        assert stream.readline().startswith(b"HTTP/1.1 101")
        while stream.readline() not in (b"\r\n", b""):
            pass
        sent = 0

        def call(method, params, session=None):
            nonlocal sent
            sent += 1
            message = {"id": sent, "method": method, "params": params, **({"sessionId": session} if session else {})}
            conn.sendall(fixture_upstream.frame(json.dumps(message).encode(), mask=os.urandom(4)))
            while got := fixture_upstream.read_frame(stream):
                answer = json.loads(got[1])
                if answer.get("id") == sent:
                    assert "error" not in answer, answer
                    return answer["result"]
            raise AssertionError("Chrome closed its DevTools connection before it answered")

        [tab] = [t for t in call("Target.getTargets", {})["targetInfos"] if t["type"] == "page" and t["url"] == url]
        session = call("Target.attachToTarget", {"targetId": tab["targetId"], "flatten": True})["sessionId"]
        call(
            "Input.dispatchKeyEvent", {"type": "rawKeyDown", **key, **({"commands": [command]} if mac else {})}, session
        )
        call("Input.dispatchKeyEvent", {"type": "keyUp", **key}, session)


def test_undo_survives_a_redraw(doc, page, agent_writes, wait_for_rev):
    open_box(page, wait_for_rev, "6-7", OLD)
    page("eval", WATCH)
    # The box opened with the keyboard in its field, the caret at its start: typed there with real keys.
    page("keyboard", "type", "Now ")
    typed = "Now " + OLD
    before = field(page)
    assert (before["value"], before["caret"][:2], before["focused"]) == (typed, [4, 4], True)

    # An agent changes another block of the file, and the shell draws the doc again.
    wait_for_rev(agent_writes(doc.read_text().replace("**beta**", "**delta**")))
    assert "delta" in page("get", "text", ".av-doc")["text"]

    # The same field, with its text, its caret and the keyboard, before its block, which stays
    # hidden; around it the doc is the new render and nothing else.
    after = field(page)
    assert after == {**before, "left": after["left"], "plain": True}
    assert after["before"] == ["6:1-7:14", True]
    # Undo takes back what was typed before the draw, a key or more at a press, and redo puts it back.
    chord(page, "undo")
    undone = field(page)["value"]
    shorter = ["Now "[:kept] + OLD for kept in range(len("Now "))]
    assert undone in shorter, f"undo took nothing back; the field left the page {after['left']} time(s)"
    presses = 1
    while field(page)["value"] != OLD:
        assert presses < len("Now "), "undo did not reach the text the box opened with"
        chord(page, "undo")
        presses += 1
    for _ in range(presses):
        chord(page, "redo")
    assert field(page)["value"] == typed
    # The draw never took the field out of the page.
    assert field(page)["left"] == 0



# The line of an item of a list inside a list, and the doc that holds them: `notes` paragraphs
# stand above the outer list, two lines each, so the item is on line 7 with none, and the doc's
# last paragraph names `step`.
ITEM = "  - nested item"


def listed(notes, step):
    above = "".join(f"Note {note}.\n\n" for note in range(1, notes + 1))
    items = f"- first item\n{ITEM}\n  - last nested\n- third item\n"
    return f"---\ntitle: plan\n---\n# Plan\n\n{above}{items}\nThen review step {step}.\n"


def test_typing_through_ten_redraws_keeps_the_field(doc, page, agent_writes, on_disk, wait_for_rev):
    wait_for_rev(agent_writes(listed(0, 0)))
    open_box(page, wait_for_rev, "7", ITEM)
    page("eval", WATCH)
    # Past the line's "  - ", so what is typed stays the item's text.
    for _ in ITEM[: ITEM.index("nested")]:
        page("press", "ArrowRight")

    letters = "abcdefghij"
    for turn in range(1, len(letters) + 1):
        page("keyboard", "type", letters[turn - 1])
        typed = "  - " + letters[:turn] + "nested item"
        caret = [4 + turn, 4 + turn]
        if turn == len(letters):
            # The last draw comes over a selection: three letters, made from the caret leftwards.
            for _ in range(3):
                page("press", "Shift+ArrowLeft")
            caret = [1 + turn, 4 + turn]
        before = field(page)
        assert (before["value"], before["caret"][:2], before["focused"]) == (typed, caret, True)

        # An agent changes the last paragraph, and at every second turn adds a paragraph above the
        # list, so the item moves two lines down. The shell draws the doc again.
        notes = turn // 2
        wait_for_rev(agent_writes(listed(notes, turn)))
        assert f"Then review step {turn}." in page("get", "text", ".av-doc")["text"]

        # The same field, never out of the page, with its text, its caret or selection and the
        # keyboard. Its box stands in the inner list, before its item, which stays hidden.
        line = 7 + 2 * notes
        assert field(page) == {**before, "before": [f"{line}:3-{line}:15", True], "plain": True}, f"draw {turn}"
    assert before["caret"][2] == "backward"

    # Undo walks back through all that was typed, to the text the box opened with; redo brings it back.
    presses = 0
    while field(page)["value"] != ITEM:
        assert presses < len(letters), "undo did not reach the text the box opened with"
        chord(page, "undo")
        presses += 1
    for _ in range(presses):
        chord(page, "redo")
    assert field(page)["value"] == typed

    # One Save gesture is one save: the file holds the typed text on the item's line, and the box closes.
    page("press", "Control+Enter")
    saved = listed(notes, len(letters)).replace(ITEM, typed).encode()
    wait_for(lambda: on_disk() == saved, "the save to reach the file")
    wait_for_rev()
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 0, "the box to close once its line is saved")
    assert page("eval", "window.posts")["result"] == ["save"]
    # The field left the page once in all: as its box closed.
    assert page("eval", "window.fieldLeft")["result"] == 1



def test_a_draw_that_moves_the_block_out_of_its_list_moves_the_box_and_leaves_nothing_behind(doc, page, agent_writes, wait_for_rev):
    # red-first: exempt preservation; a box that cannot stay through a draw is put back as it was before any could
    wait_for_rev(agent_writes(listed(0, 0)))
    open_box(page, wait_for_rev, "7", ITEM)
    page("eval", WATCH)
    page("keyboard", "type", "ab")
    before = field(page)
    assert (before["value"], before["caret"][:2], before["focused"]) == ("ab" + ITEM, [2, 2], True)

    # An agent takes the outer item away: the inner list is the doc's one list now, and no list
    # of the new render stands where the box stood, inside an item of another list.
    flat = listed(0, 0).replace("- first item\n", "")
    wait_for_rev(agent_writes(flat))

    # The box stands before its item all the same, with its text, its caret and the keyboard, and
    # nothing is left of the lists it stood in.
    after = field(page)
    assert after == {**before, "left": after["left"], "before": ["6:3-6:15", True], "plain": True}

    # With my change taken back the box holds no change of mine, and it closes as an agent takes
    # its item away: the doc then holds the new render's one list and no box.
    page("fill", "#av-edit-field", ITEM)
    wait_for_rev(agent_writes(flat.replace(ITEM + "\n", "")))
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 0, "the box to close once its item is gone")
    assert page("get", "count", ".av-doc ul")["count"] == 1
    assert page("get", "text", ".av-doc ul")["text"].split() == ["last", "nested", "third", "item"]



# The box of each draft's mark and of the doc's first outer list item, as the window shows them:
# left, top, width and height in whole pixels.
MARKED = """(() => {
  const box = (node) => { const r = node.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round) }
  return {
    marks: [...document.querySelectorAll(".av-marks .av-draft")].map(box),
    item: box(document.querySelector(".av-doc > ul > li")),
  }
})()"""


def test_a_keeper_that_takes_the_box_away_does_not_lose_it(doc, page, agent_writes, wait_for_rev):
    open_box(page, wait_for_rev, "6-7", OLD)
    page("keyboard", "type", "ab")
    typed = "ab" + OLD
    # A keeper asked before the box's, whose way of placing its node empties the doc's root: its
    # listener is on the capture side, so the shell asks its place first. At the second draw the
    # heading is gone with the emptied root, so that draw keeps nothing but the box. Errors no
    # script caught are counted.
    page("eval", """(() => {
      window.errors = []
      window.addEventListener("error", (e) => { window.errors.push(e.message) })
      document.addEventListener("av:beforedoc", (e) => {
        e.detail.keep(document.querySelector(".av-doc h1"), () => {
          document.querySelector(".av-doc").replaceChildren()
        })
      }, true)
      return true
    })()""")

    text = doc.read_text()
    wait_for_rev(agent_writes(text.replace("**beta**", "**delta**")))
    wait_for_rev(agent_writes(text.replace("**beta**", "**zeta**")))

    # Neither draw reported an error, and the box stands in its block's place with what was typed.
    assert page("eval", "window.errors")["result"] == []

    def placed():
        return page("eval", """(() => {
          const box = document.querySelector("#av-edit-box"), next = box?.nextElementSibling
          return box && next && [next.getAttribute("data-sourcepos"), next.classList.contains("editing")]
        })()""")["result"]

    wait_for(lambda: placed() == ["6:1-7:14", True], "the box to stand in its block's place")
    assert page("get", "value", "#av-edit-field")["value"] == typed



def test_closing_a_box_leaves_the_blocks_tab_stops_alone(doc, page):
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")
    wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 4, "the blocks to be Tab stops")
    # A click on the paragraph of lines 6 and 7 opens its box. Edit off leaves the box open but
    # takes every block's Tab stop, and Esc closes the clean box: the keyboard goes to the block,
    # which takes a plain tabindex to hold it.
    page("click", ".av-doc [data-sourcepos='6:1-7:14']")
    wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to open")
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "false", "Edit to turn off")
    page("click", "#av-edit-field")
    page("press", "Escape")
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 0, "the box to close")
    # `e` turns Edit on again while the keyboard is on that block, so its Tab stop comes back as
    # the box's own -1, and Tab then takes the keyboard off it.
    page("press", "e")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on again")
    page("press", "Tab")

    wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 4, "every block to be a Tab stop")
    assert page("get", "attr", ".av-doc [data-sourcepos='6:1-7:14']", "tabindex")["value"] == "0"



# A table, its header on line 6 and its body row on line 8: the cell `one` is 8:2-8:6.
TABLE = "---\ntitle: plan\n---\n# Plan\n\n| a | bb |\n| --- | --- |\n| one | two |\n"


def test_table_cell_edit_isolated(doc, page, agent_writes, on_disk, wait_for_rev):
    wait_for_rev(agent_writes(TABLE))
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")

    page("click", ".av-doc td[data-sourcepos='8:2-8:6']")
    until(
        page,
        "document.querySelector('#av-edit-field')?.value === 'one'",
        "the box's field to hold the cell's words alone",
        seconds=30,
    )
    page("fill", "#av-edit-field", "first")
    page("press", "Control+Enter")

    wait_for(lambda: on_disk() != TABLE.encode(), "the save to reach the file")
    wait_for_rev()
    # Only the cell's words changed: the row keeps its spaces and pipes, and every other line is as it was.
    assert on_disk() == TABLE.replace("| one | two |", "| first | two |").encode()


def test_save_and_next_queue(doc, page, on_disk, wait_for_rev):
    open_box(page, wait_for_rev, "6-7", OLD)
    page("fill", "#av-edit-field", NEW)
    # A second block is clicked while the first box holds changes: it is saved, then that block opens.
    page("click", ".av-doc p[data-sourcepos^='9:']")

    wait_for(lambda: on_disk() == SAVED, "the first box's save to reach the file")
    wait_for_rev()
    until(
        page,
        "document.querySelector('#av-edit-field')?.value === 'Then review the **beta** step.'",
        "the queued block to open once the save landed",
        seconds=30,
    )
    assert "line 9" in page("get", "text", "#av-edit-box .be-head")["text"]


# A one-line save in place of the two lines above the queued block: it moves up one line.
SHORT = "Ship the `gamma` step first."
SAVED_SHORT = b"---\ntitle: plan\n---\n# Plan\n\nShip the `gamma` step first.\n\nThen review the **beta** step.\n"


def test_save_and_next_follows_a_save_that_changes_the_line_count(doc, page, on_disk, wait_for_rev):
    open_box(page, wait_for_rev, "6-7", OLD)
    page("fill", "#av-edit-field", SHORT)
    page("click", ".av-doc p[data-sourcepos^='9:']")

    wait_for(lambda: on_disk() == SAVED_SHORT, "the shortened save to reach the file")
    wait_for_rev()
    # The click named line 9 of the text before the save; the block is line 8 after it.
    until(
        page,
        "document.querySelector('#av-edit-field')?.value === 'Then review the **beta** step.'",
        "the queued block to open on the text the save made",
        seconds=30,
    )
    assert "line 8" in page("get", "text", "#av-edit-box .be-head")["text"]


def test_first_block_after_white_space(doc, page, agent_writes, on_disk, wait_for_rev):
    wait_for_rev(agent_writes(" \n\t\n"))
    page("click", "#av-edit")
    until(page, "document.querySelector('#av-edit-first') !== null", "the first block's place to show", seconds=30)

    page("click", "#av-edit-first")
    until(page, "document.querySelector('#av-edit-field') !== null", "the first box to open", seconds=30)
    # The offer is the block after the white space: its box starts empty rather than replacing it.
    assert page("get", "value", "#av-edit-field")["value"] == ""
    page("fill", "#av-edit-field", "Block")
    page("press", "Control+Enter")

    wait_for(lambda: on_disk() == b" \n\t\nBlock\n", "the block to reach the file after its white space")
    wait_for_rev()


def test_first_block_in_empty_file(doc, page, agent_writes, on_disk, wait_for_rev):
    wait_for_rev(agent_writes(""))
    page("click", "#av-edit")
    until(page, "document.querySelector('#av-edit-first') !== null", "the first block's place to show", seconds=30)

    page("click", "#av-edit-first")
    until(page, "document.querySelector('#av-edit-field') !== null", "the first box to open", seconds=30)
    page("fill", "#av-edit-field", "# First\n\nA block.")
    page("press", "Control+Enter")

    wait_for(lambda: on_disk() == b"# First\n\nA block.\n", "the first block to reach the empty file")
    wait_for_rev()


def test_a_mark_is_right_after_a_draw_around_a_box(doc, page, agent_writes, wait_for_rev):
    wait_for_rev(agent_writes(listed(0, 0)))
    open_box(page, wait_for_rev, "7", ITEM)
    # A comment on the outer item, which the box stands in: Comment on, a click on the item's own
    # words, and Edit on again, which turns Comment off, so the draft's mark is the only one.
    comment_mode(page)
    left, top = page("eval", MARKED)["result"]["item"][:2]
    click_at(page, (left + 30, top + 8))
    add_comment(page, "about the first item")
    page("click", "#av-edit")
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true", "Edit to turn on")
    wait_for(lambda: len(page("eval", MARKED)["result"]["marks"]) == 1, "the draft's mark alone to show")
    before = page("eval", MARKED)["result"]
    assert before["marks"] == [before["item"]]

    # An agent changes a word of the last paragraph: the doc keeps its height and nothing scrolls,
    # so the marks are drawn by the draw alone.
    wait_for_rev(agent_writes(listed(0, 1)))

    # The mark covers the item where it stands, which is where it stood: not the doc's end.
    after = page("eval", MARKED)["result"]
    assert after["item"] == before["item"]
    assert after["marks"] == [after["item"]]

